import base64
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import orjson
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.trust import AuditTrail

from motionile.core.clock import FrozenClock
from motionile.modules.notifications.exceptions import (
    SesNotificationsDisabledError,
    SnsMessageInvalidError,
    SnsSignatureInvalidError,
    SnsTopicMismatchError,
)
from motionile.modules.notifications.ses_events import parse_ses_feedback
from motionile.modules.notifications.ses_webhook import SesWebhookService
from motionile.modules.notifications.sns import (
    SnsVerifier,
    parse_sns_message,
    require_signing_cert_url,
    require_subscribe_url,
    string_to_sign,
)

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
REGION = "ap-south-1"
TOPIC = "arn:aws:sns:ap-south-1:123456789012:motionile-production-ses-events"
CERT_URL = "https://sns.ap-south-1.amazonaws.com/SimpleNotificationService-0123456789abcdef.pem"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def certificate(not_after: datetime = NOW + timedelta(days=30)) -> bytes:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
    built = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(KEY.public_key())
        .serial_number(1)
        .not_valid_before(NOW - timedelta(days=1))
        .not_valid_after(not_after)
        .sign(KEY, hashes.SHA256())
    )
    return built.public_bytes(serialization.Encoding.PEM)


@dataclass
class Certificates:
    pem: bytes = field(default_factory=certificate)
    fetched: list[str] = field(default_factory=list[str])

    async def certificate(self, url: str) -> bytes:
        self.fetched.append(url)
        return self.pem


@dataclass
class Ledger:
    claimed: set[str] = field(default_factory=set[str])

    async def claim(self, message_id: str) -> bool:
        if message_id in self.claimed:
            return False
        self.claimed.add(message_id)
        return True

    async def release(self, message_id: str) -> None:
        self.claimed.discard(message_id)


@dataclass
class Confirmer:
    urls: list[str] = field(default_factory=list[str])

    async def confirm(self, url: str) -> None:
        self.urls.append(url)


@dataclass
class Writer:
    rows: dict[str, tuple[str, str | None, dict[str, Any]]] = field(
        default_factory=dict[str, tuple[str, str | None, dict[str, Any]]]
    )
    fail: bool = False

    async def upsert(
        self, email: str, reason: str, *, source_event: str | None, details: dict[str, Any], created_by: None = None
    ) -> bool:
        del created_by
        if self.fail:
            raise RuntimeError("database down")
        created = email not in self.rows
        self.rows[email] = (reason, source_event, details)
        return created


@asynccontextmanager
async def transaction() -> AsyncGenerator[AsyncSession]:
    async with AsyncSession() as session:
        yield session


@dataclass
class Harness:
    service: SesWebhookService
    certificates: Certificates
    ledger: Ledger
    confirmer: Confirmer
    writer: Writer
    audit: AuditTrail


def build(topic: str | None = TOPIC, pem: bytes | None = None) -> Harness:
    certificates = Certificates(pem or certificate())
    ledger = Ledger()
    confirmer = Confirmer()
    writer = Writer()
    audit = AuditTrail()
    service = SesWebhookService(
        topic_arn=topic,
        verifier=SnsVerifier(certificates, FrozenClock(NOW)),
        ledger=ledger,
        confirmer=confirmer,
        transaction=transaction,
        writer_factory=lambda _session: writer,
        audit=audit.record,
    )
    return Harness(service, certificates, ledger, confirmer, writer, audit)


def signed(fields: dict[str, str], version: str = "2") -> bytes:
    message = {**fields, "SignatureVersion": version, "SigningCertURL": CERT_URL, "Signature": "AA=="}
    parsed = parse_sns_message(orjson.dumps(message))
    algorithm: hashes.HashAlgorithm = hashes.SHA256() if version == "2" else hashes.SHA1()  # noqa: S303
    signature = KEY.sign(string_to_sign(parsed), padding.PKCS1v15(), algorithm)
    message["Signature"] = base64.b64encode(signature).decode()
    return orjson.dumps(message)


def notification(payload: dict[str, Any], message_id: str = "msg-1", topic: str = TOPIC) -> dict[str, str]:
    return {
        "Type": "Notification",
        "MessageId": message_id,
        "TopicArn": topic,
        "Message": orjson.dumps(payload).decode(),
        "Timestamp": "2026-11-04T11:59:00.000Z",
    }


def bounce(kind: str, *addresses: str, event_publishing: bool = True) -> dict[str, Any]:
    key = "eventType" if event_publishing else "notificationType"
    return {
        key: "Bounce",
        "mail": {"messageId": "ses-1"},
        "bounce": {
            "bounceType": kind,
            "bounceSubType": "General",
            "bouncedRecipients": [{"emailAddress": address, "diagnosticCode": "550"} for address in addresses],
            "feedbackId": "feedback-1",
            "timestamp": "2026-11-04T11:58:00.000Z",
        },
    }


async def test_a_permanent_bounce_in_the_event_publishing_format_suppresses_each_recipient() -> None:
    harness = build()
    body = signed(notification(bounce("Permanent", "Gone@Example.com", "also@example.com")))

    outcome = await harness.service.handle(body, "Notification")

    assert outcome == "processed"
    assert set(harness.writer.rows) == {"Gone@Example.com", "also@example.com"}
    reason, source, details = harness.writer.rows["also@example.com"]
    assert (reason, source) == ("bounce", "msg-1")
    assert details["bounceType"] == "Permanent"
    assert "diagnosticCode" not in details
    (event,) = harness.audit.events
    assert event.action == "notifications.suppression_recorded"
    assert "Gone@Example.com" not in orjson.dumps(event.metadata).decode()


async def test_a_legacy_complaint_suppresses_with_the_complaint_reason_and_signature_version_one() -> None:
    harness = build()
    payload = {
        "notificationType": "Complaint",
        "complaint": {
            "complainedRecipients": [{"emailAddress": "angry@example.com"}],
            "feedbackId": "feedback-2",
            "complaintFeedbackType": "abuse",
        },
    }

    outcome = await harness.service.handle(signed(notification(payload), version="1"), None)

    assert outcome == "processed"
    assert harness.writer.rows["angry@example.com"][0] == "complaint"


async def test_a_transient_bounce_changes_nothing() -> None:
    harness = build()

    outcome = await harness.service.handle(signed(notification(bounce("Transient", "soft@example.com"))), None)

    assert outcome == "ignored"
    assert harness.writer.rows == {}


async def test_a_duplicate_message_is_processed_once() -> None:
    harness = build()
    body = signed(notification(bounce("Permanent", "gone@example.com", event_publishing=False)))

    assert await harness.service.handle(body, None) == "processed"
    assert await harness.service.handle(body, None) == "duplicate"
    assert len(harness.audit.events) == 1


async def test_a_failure_releases_the_message_so_sns_can_retry() -> None:
    harness = build()
    harness.writer.fail = True
    body = signed(notification(bounce("Permanent", "gone@example.com")))

    with pytest.raises(RuntimeError):
        await harness.service.handle(body, None)

    assert harness.ledger.claimed == set()


async def test_a_tampered_message_is_rejected() -> None:
    harness = build()
    message = orjson.loads(signed(notification(bounce("Permanent", "gone@example.com"))))
    message["Message"] = orjson.dumps(bounce("Permanent", "victim@example.com")).decode()

    with pytest.raises(SnsSignatureInvalidError):
        await harness.service.handle(orjson.dumps(message), None)

    assert harness.writer.rows == {}


async def test_an_expired_signing_certificate_is_rejected() -> None:
    harness = build(pem=certificate(not_after=NOW - timedelta(minutes=1)))

    with pytest.raises(SnsSignatureInvalidError):
        await harness.service.handle(signed(notification(bounce("Permanent", "a@example.com"))), None)


async def test_another_topic_is_rejected_before_the_certificate_is_fetched() -> None:
    harness = build()
    other = "arn:aws:sns:ap-south-1:123456789012:someone-else"

    with pytest.raises(SnsTopicMismatchError):
        await harness.service.handle(signed(notification(bounce("Permanent", "a@example.com"), topic=other)), None)

    assert harness.certificates.fetched == []


async def test_the_endpoint_is_disabled_without_a_topic() -> None:
    harness = build(topic=None)

    with pytest.raises(SesNotificationsDisabledError):
        await harness.service.handle(b"{}", None)


async def test_a_header_that_disagrees_with_the_body_is_rejected() -> None:
    harness = build()

    with pytest.raises(SnsMessageInvalidError):
        await harness.service.handle(
            signed(notification(bounce("Permanent", "a@example.com"))), "SubscriptionConfirmation"
        )


def subscription(url: str) -> dict[str, str]:
    return {
        "Type": "SubscriptionConfirmation",
        "MessageId": "sub-1",
        "TopicArn": TOPIC,
        "Message": "You have chosen to subscribe to the topic.",
        "Timestamp": "2026-11-04T11:59:00.000Z",
        "Token": "token-1",
        "SubscribeURL": url,
    }


async def test_a_subscription_confirmation_visits_the_validated_url_once() -> None:
    harness = build()
    url = f"https://sns.ap-south-1.amazonaws.com/?Action=ConfirmSubscription&TopicArn={TOPIC}&Token=token-1"
    body = signed(subscription(url))

    assert await harness.service.handle(body, "SubscriptionConfirmation") == "confirmed"
    assert await harness.service.handle(body, "SubscriptionConfirmation") == "duplicate"
    assert harness.confirmer.urls == [url]


async def test_a_subscription_url_on_another_host_is_never_visited() -> None:
    harness = build()
    url = f"https://attacker.example/?Action=ConfirmSubscription&TopicArn={TOPIC}&Token=token-1"

    with pytest.raises(SnsMessageInvalidError):
        await harness.service.handle(signed(subscription(url)), None)

    assert harness.confirmer.urls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://sns.ap-south-1.amazonaws.com/cert.pem",
        "https://sns.us-east-1.amazonaws.com/cert.pem",
        "https://sns.ap-south-1.amazonaws.com.evil.example/cert.pem",
        "https://sns.ap-south-1.amazonaws.com/cert.txt",
        "https://user@sns.ap-south-1.amazonaws.com/cert.pem",
        "https://sns.ap-south-1.amazonaws.com:8443/cert.pem",
    ],
)
def test_signing_certificates_come_only_from_the_topic_region(url: str) -> None:
    with pytest.raises(SnsSignatureInvalidError):
        require_signing_cert_url(url, REGION)


def test_the_topic_region_certificate_url_is_accepted() -> None:
    assert require_signing_cert_url(CERT_URL, REGION) == CERT_URL


def test_the_subscribe_url_must_name_the_topic() -> None:
    url = "https://sns.ap-south-1.amazonaws.com/?Action=ConfirmSubscription&TopicArn=arn:aws:sns:x&Token=t"

    with pytest.raises(SnsMessageInvalidError):
        require_subscribe_url(url, REGION, TOPIC)


def test_the_string_to_sign_follows_the_documented_field_order() -> None:
    fields = notification({"eventType": "Bounce"})
    message = parse_sns_message(
        orjson.dumps(
            {**fields, "Subject": "Hi", "SignatureVersion": "2", "Signature": "AA==", "SigningCertURL": CERT_URL}
        )
    )

    lines = string_to_sign(message).decode().split("\n")

    assert lines[0::2][:-1] == ["Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type"]
    assert lines[-1] == ""


def test_unknown_payloads_are_ignored() -> None:
    assert parse_ses_feedback("not json").kind == "ignored"
    assert parse_ses_feedback(orjson.dumps({"eventType": "Delivery"}).decode()).kind == "ignored"
