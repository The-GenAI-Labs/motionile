import hashlib
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from typing import Any, Final, Literal, Protocol

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.errors import ServiceUnavailableError
from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeHttpClient
from motionile.core.redis import RedisStore
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.notifications.exceptions import (
    SesNotificationsDisabledError,
    SnsMessageInvalidError,
    SnsTopicMismatchError,
)
from motionile.modules.notifications.repository import SuppressionRepository
from motionile.modules.notifications.ses_events import SesFeedback, parse_ses_feedback
from motionile.modules.notifications.sns import (
    SnsMessage,
    SnsVerifier,
    parse_sns_message,
    require_subscribe_url,
    topic_region,
)

type SesWebhookOutcome = Literal["processed", "duplicate", "confirmed", "ignored"]
type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]

MESSAGE_NAMESPACE: Final = "notifications.sns_message"
MESSAGE_TTL: Final = timedelta(days=14)
CONFIRM_MAX_BYTES: Final = 64 * 1024
HTTP_OK: Final = 200
SUPPRESSION_ACTION: Final = "notifications.suppression_recorded"

logger = structlog.get_logger(__name__)


class MessageLedger(Protocol):
    async def claim(self, message_id: str) -> bool: ...

    async def release(self, message_id: str) -> None: ...


class SubscriptionConfirmer(Protocol):
    async def confirm(self, url: str) -> None: ...


class SuppressionWriter(Protocol):
    async def upsert(
        self,
        email: str,
        reason: str,
        *,
        source_event: str | None,
        details: dict[str, Any],
        created_by: None = None,
    ) -> bool: ...


type WriterFactory = Callable[[AsyncSession], SuppressionWriter]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[object]]


class SnsConfirmationFailedError(ServiceUnavailableError):
    default_code = "sns_confirmation_failed"
    title = "The SNS subscription could not be confirmed"


class RedisMessageLedger:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    def _key(self, message_id: str) -> str:
        return self._store.keys.key(MESSAGE_NAMESPACE, hashlib.sha256(message_id.encode("utf-8")).hexdigest())

    async def claim(self, message_id: str) -> bool:
        return await self._store.set_if_absent(self._key(message_id), b"1", ttl=MESSAGE_TTL)

    async def release(self, message_id: str) -> None:
        await self._store.delete(self._key(message_id))


class HttpSubscriptionConfirmer:
    def __init__(self, client: SafeHttpClient) -> None:
        self._client = client

    async def confirm(self, url: str) -> None:
        try:
            response = await self._client.get(url, max_bytes=CONFIRM_MAX_BYTES)
        except (OutboundRequestBlockedError, ResponseTooLargeError, OSError) as error:
            logger.warning("notifications.sns_confirmation_unavailable", error=type(error).__name__)
            raise SnsConfirmationFailedError from error
        if response.status_code != HTTP_OK:
            logger.warning("notifications.sns_confirmation_rejected", status=response.status_code)
            raise SnsConfirmationFailedError


class SesWebhookService:
    def __init__(  # noqa: PLR0913
        self,
        *,
        topic_arn: str | None,
        verifier: SnsVerifier,
        ledger: MessageLedger,
        confirmer: SubscriptionConfirmer,
        transaction: Transaction,
        writer_factory: WriterFactory = SuppressionRepository,
        audit: AuditRecorder = record,
    ) -> None:
        self._topic_arn = topic_arn
        self._verifier = verifier
        self._ledger = ledger
        self._confirmer = confirmer
        self._transaction = transaction
        self._writer_factory = writer_factory
        self._audit = audit

    async def handle(self, raw: bytes, header_type: str | None) -> SesWebhookOutcome:
        topic_arn = self._topic_arn
        if topic_arn is None:
            raise SesNotificationsDisabledError
        message = parse_sns_message(raw)
        if header_type is not None and header_type != message.type:
            raise SnsMessageInvalidError
        if message.topic_arn != topic_arn:
            raise SnsTopicMismatchError
        region = topic_region(topic_arn)
        await self._verifier.verify(message, region)
        if not await self._ledger.claim(message.message_id):
            return "duplicate"
        try:
            return await self._dispatch(message, region, topic_arn)
        except Exception:
            await self._ledger.release(message.message_id)
            raise

    async def _dispatch(self, message: SnsMessage, region: str, topic_arn: str) -> SesWebhookOutcome:
        if message.type == "SubscriptionConfirmation":
            url = require_subscribe_url(message.subscribe_url or "", region, topic_arn)
            await self._confirmer.confirm(url)
            logger.info("notifications.sns_subscription_confirmed")
            return "confirmed"
        if message.type == "UnsubscribeConfirmation":
            logger.warning("notifications.sns_unsubscribed")
            return "ignored"
        feedback = parse_ses_feedback(message.message)
        if feedback.kind == "ignored":
            if feedback.transient:
                logger.info("notifications.ses_transient_bounce", recipients=feedback.transient)
            return "ignored"
        await self._suppress(feedback, message.message_id)
        return "processed"

    async def _suppress(self, feedback: SesFeedback, message_id: str) -> None:
        async with self._transaction() as session:
            writer = self._writer_factory(session)
            created = 0
            for address in feedback.recipients:
                details = {**feedback.details, "notification": feedback.kind}
                if await writer.upsert(address, feedback.kind, source_event=message_id, details=details):
                    created += 1
            await self._audit(
                session,
                AuditEvent(
                    action=SUPPRESSION_ACTION,
                    actor_type=ActorType.SYSTEM,
                    target_type="email_suppression",
                    metadata={
                        "reason": feedback.kind,
                        "recipients": len(feedback.recipients),
                        "created": created,
                        "sourceEvent": message_id,
                    },
                ),
                None,
            )
        logger.info(
            "notifications.ses_feedback_recorded",
            reason=feedback.kind,
            recipients=len(feedback.recipients),
            created=created,
        )
