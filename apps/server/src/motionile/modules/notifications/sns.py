import base64
import binascii
import hashlib
import re
from datetime import timedelta
from typing import Final, Literal, Protocol
from urllib.parse import parse_qs, urlsplit

import structlog
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from motionile.core.clock import Clock
from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeHttpClient
from motionile.core.redis import RedisStore
from motionile.modules.notifications.exceptions import SnsMessageInvalidError, SnsSignatureInvalidError

type SnsMessageType = Literal["Notification", "SubscriptionConfirmation", "UnsubscribeConfirmation"]

SNS_HOST_PATTERN: Final = re.compile(r"^sns\.[a-z0-9-]+\.amazonaws\.com$")
CERT_NAMESPACE: Final = "notifications.sns_cert"
CERT_TTL: Final = timedelta(hours=24)
MAX_CERT_BYTES: Final = 16 * 1024
HTTP_OK: Final = 200
NOTIFICATION_FIELDS: Final = ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type")
SUBSCRIPTION_FIELDS: Final = ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type")

logger = structlog.get_logger(__name__)


class SnsMessage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    type: SnsMessageType = Field(alias="Type")
    message_id: str = Field(alias="MessageId", min_length=1, max_length=255)
    topic_arn: str = Field(alias="TopicArn", min_length=1, max_length=512)
    message: str = Field(alias="Message", max_length=256 * 1024)
    timestamp: str = Field(alias="Timestamp", min_length=1, max_length=64)
    signature_version: Literal["1", "2"] = Field(alias="SignatureVersion")
    signature: str = Field(alias="Signature", min_length=1, max_length=4096)
    signing_cert_url: str = Field(alias="SigningCertURL", min_length=1, max_length=2048)
    subject: str | None = Field(default=None, alias="Subject", max_length=1024)
    subscribe_url: str | None = Field(default=None, alias="SubscribeURL", max_length=4096)
    token: str | None = Field(default=None, alias="Token", max_length=4096)

    def field_value(self, name: str) -> str | None:
        values: dict[str, str | None] = {
            "Message": self.message,
            "MessageId": self.message_id,
            "Subject": self.subject,
            "Timestamp": self.timestamp,
            "TopicArn": self.topic_arn,
            "Type": self.type,
            "SubscribeURL": self.subscribe_url,
            "Token": self.token,
        }
        return values[name]


def parse_sns_message(raw: bytes) -> SnsMessage:
    try:
        return SnsMessage.model_validate_json(raw)
    except ValidationError as error:
        raise SnsMessageInvalidError from error


def string_to_sign(message: SnsMessage) -> bytes:
    fields = NOTIFICATION_FIELDS if message.type == "Notification" else SUBSCRIPTION_FIELDS
    lines: list[str] = []
    for name in fields:
        value = message.field_value(name)
        if value is None:
            if name == "Subject":
                continue
            raise SnsMessageInvalidError
        lines.extend((name, value))
    return ("\n".join(lines) + "\n").encode("utf-8")


def topic_region(topic_arn: str) -> str:
    return topic_arn.split(":")[3]


def sns_host(region: str) -> str:
    return f"sns.{region}.amazonaws.com"


def require_signing_cert_url(url: str, region: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if (
        parts.scheme != "https"
        or parts.port not in {None, 443}
        or parts.username
        or parts.password
        or SNS_HOST_PATTERN.fullmatch(host) is None
        or host != sns_host(region)
        or not parts.path.endswith(".pem")
        or parts.query
        or parts.fragment
    ):
        raise SnsSignatureInvalidError
    return url


def require_subscribe_url(url: str, region: str, topic_arn: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    query = parse_qs(parts.query)
    if (
        parts.scheme != "https"
        or parts.port not in {None, 443}
        or parts.username
        or parts.password
        or host != sns_host(region)
        or parts.path not in {"", "/"}
        or parts.fragment
        or query.get("Action") != ["ConfirmSubscription"]
        or query.get("TopicArn") != [topic_arn]
        or len(query.get("Token", [])) != 1
    ):
        raise SnsMessageInvalidError
    return url


class CertificateSource(Protocol):
    async def certificate(self, url: str) -> bytes: ...


class SnsVerifier:
    def __init__(self, certificates: CertificateSource, clock: Clock) -> None:
        self._certificates = certificates
        self._clock = clock

    async def verify(self, message: SnsMessage, region: str) -> None:
        url = require_signing_cert_url(message.signing_cert_url, region)
        try:
            signature = base64.b64decode(message.signature, validate=True)
        except (binascii.Error, ValueError) as error:
            raise SnsSignatureInvalidError from error
        pem = await self._certificates.certificate(url)
        try:
            certificate = x509.load_pem_x509_certificate(pem)
        except ValueError as error:
            raise SnsSignatureInvalidError from error
        now = self._clock.now()
        if not certificate.not_valid_before_utc <= now <= certificate.not_valid_after_utc:
            raise SnsSignatureInvalidError
        key = certificate.public_key()
        if not isinstance(key, RSAPublicKey):
            raise SnsSignatureInvalidError
        algorithm: hashes.HashAlgorithm = hashes.SHA256() if message.signature_version == "2" else hashes.SHA1()  # noqa: S303
        try:
            key.verify(signature, string_to_sign(message), padding.PKCS1v15(), algorithm)
        except InvalidSignature as error:
            raise SnsSignatureInvalidError from error


class CachedCertificateSource:
    def __init__(self, client: SafeHttpClient, store: RedisStore) -> None:
        self._client = client
        self._store = store

    def _key(self, url: str) -> str:
        return self._store.keys.key(CERT_NAMESPACE, hashlib.sha256(url.encode("utf-8")).hexdigest())

    async def certificate(self, url: str) -> bytes:
        key = self._key(url)
        cached = await self._store.get(key)
        if cached is not None:
            return cached
        try:
            response = await self._client.get(url, max_bytes=MAX_CERT_BYTES)
        except (OutboundRequestBlockedError, ResponseTooLargeError, OSError) as error:
            logger.warning("notifications.sns_certificate_unavailable", error=type(error).__name__)
            raise SnsSignatureInvalidError from error
        if response.status_code != HTTP_OK or b"-----BEGIN CERTIFICATE-----" not in response.content:
            raise SnsSignatureInvalidError
        await self._store.set(key, response.content, ttl=CERT_TTL)
        return response.content
