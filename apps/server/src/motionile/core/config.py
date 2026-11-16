import base64
import binascii
import hashlib
import json
import os
import re
import ssl
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, EllipticCurvePrivateKey
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

LOCAL_DATABASE_URL = "postgresql://motionile:motionile@localhost:5432/motionile"
LOCAL_REDIS_URL = "redis://localhost:6379/0"
REDIS_AUTH_TOKEN_PATTERN = re.compile(r"[\x21\x23-\x2E\x30-\x3F\x41-\x7E]{16,128}")
ASYNCPG_SCHEME = "postgresql+asyncpg"
PSYCOPG_SCHEME = "postgresql+psycopg"
LIBPQ_ONLY_PARAMETERS = frozenset({"channel_binding", "options", "target_session_attrs", "gssencmode"})
POSTGRES_SCHEMES = ("postgresql://", "postgres://")
VERIFYING_SSL_MODES = frozenset({"verify-ca", "verify-full"})
CERTIFICATE_PARAMETERS = frozenset({"sslrootcert", "sslcert", "sslkey", "sslcrl"})
SYSTEM_ROOT_CERTIFICATES = "system"
DEVELOPMENT_CURSOR_SIGNING_SEED = "motionile-development-pagination-secret-not-for-production"
DEVELOPMENT_ENCRYPTION_KEY = base64.b64encode(b"motionile-dev-encryption-key-32b").decode()
AES_256_KEY_BYTES = 32
MINIMUM_SECRET_LENGTH = 32
MAX_KEY_ID_LENGTH = 64
RAZORPAY_API_BASE_URL = "https://api.razorpay.com"
REPORT_PREFIX_PATTERN = r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*$"
ELEVENLABS_API_BASE_URL = "https://api.elevenlabs.io"
OPENAI_API_BASE_URL = "https://api.openai.com"
LANGFUSE_DEFAULT_HOST = "https://cloud.langfuse.com"
MAX_RENDER_PAGES = 8
HOST_LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
HOST_NAME_PATTERN = re.compile(rf"^(?=.{{1,253}}$){HOST_LABEL}(\.{HOST_LABEL})*$")
PEM_MARKER = "-----BEGIN"
DEFAULT_BOT_USER_AGENT = "MotionileBot/1.0 (+https://motionile.com/bot)"
BOT_USER_AGENT_PATTERN = re.compile(r"^[\x21-\x7E][\x20-\x7E]{0,199}$")
BOT_CONTACT_PATTERN = re.compile(r"\(\+https?://[^\s)]+\)")
GRAPH_API_VERSION_PATTERN = r"^v[0-9]{1,2}\.[0-9]{1,2}$"
SNS_TOPIC_ARN_PATTERN = re.compile(r"^arn:aws:sns:[a-z]{2}(-[a-z]+)+-[0-9]:[0-9]{12}:[A-Za-z0-9_-]{1,256}$")
DEVELOPMENT_RELEASE_VERSION = "0.0.0-dev"
RELEASE_VERSION_PATTERN = r"^[0-9A-Za-z][0-9A-Za-z.+-]{0,63}$"
MAX_CLIENT_ID_LENGTH = 2048
DEFAULT_MCP_MAX_REQUEST_BYTES = 2 * 1024 * 1024
MCP_HOST_PATTERN = re.compile(rf"^(?=.{{1,253}}(:|$)){HOST_LABEL}(\.{HOST_LABEL})*(:([0-9]{{1,5}}|\*))?$")
DEFAULT_VERIFIED_MCP_CLIENT_IDS = (
    "https://claude.ai/oauth/mcp-oauth-client-metadata",
    "https://claude.ai/oauth/claude-code-client-metadata",
    "https://chatgpt.com/oauth/client.json",
)
PUBLISHING_CLIENT_GROUPS: dict[str, str] = {
    "youtube": "google",
    "blogger": "google",
    "linkedin": "linkedin",
    "linkedin_pages": "linkedin_pages",
    "facebook": "facebook",
    "instagram": "facebook",
    "threads": "threads",
    "x": "x",
    "tiktok": "tiktok",
}

DEFAULT_MODERATION_MODEL = "omni-moderation-2024-09-26"
DEFAULT_OPENAI_IMAGE_MODEL = "gpt-image-2.5-flare-2026-09-08"
PROVIDER_MODEL_PATTERN = r"^[a-z0-9][a-z0-9.-]{0,99}$"
DEFAULT_INJECTION_MODEL_DIR = Path("/opt/models/prompt-guard-2")
INJECTION_PARITY_FILE = "parity.json"
INJECTION_MODEL_FILE = "model.onnx"
INJECTION_TOKENIZER_FILE = "tokenizer.json"
INJECTION_MODEL_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"
SHA256_HEX_PATTERN = r"^[0-9a-f]{64}$"
HASH_BLOCK_BYTES = 1024 * 1024
CERTIFICATE_MARKER = b"-----BEGIN CERTIFICATE-----"
MIN_SIGNING_CHAIN_LENGTH = 2
KMS_KEY_ARN_PATTERN = re.compile(
    r"^arn:aws:kms:[a-z]{2}(-[a-z]+)+-[0-9]:[0-9]{12}:"
    r"(key/(mrk-[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    r"|alias/[A-Za-z0-9/_-]{1,250})$"
)

type X264Preset = Literal["veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"]
type AudioProviderName = Literal["elevenlabs", "openai"]
type SearchProviderName = Literal["tavily", "exa", "fake"]
type ModerationProviderName = Literal["openai", "fake"]
type ChildSafetyProviderName = Literal["none", "fake", "hive", "safer", "photodna"]
type SecondImageProviderName = Literal["none", "bfl", "gemini"]
type ProvenanceSignerName = Literal["local", "kms"]


class AppEnv(StrEnum):
    LOCAL = "local"
    CI = "ci"
    STAGING = "staging"
    PRODUCTION = "production"


class AppRole(StrEnum):
    SERVICE = "service"
    RENDER_WORKER = "render_worker"
    MIGRATOR = "migrator"


SERVICE_CHECKED_ROLES: frozenset[AppRole] = frozenset({AppRole.SERVICE, AppRole.MIGRATOR})


class ProvidersMode(StrEnum):
    FAKE = "fake"
    LIVE = "live"


class MediaDeliveryMode(StrEnum):
    CLOUDFRONT = "cloudfront"
    PRESIGNED = "presigned"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


DEPLOYED_ENVIRONMENTS = frozenset({AppEnv.STAGING, AppEnv.PRODUCTION})
TEST_ROUTE_ENVIRONMENTS = frozenset({AppEnv.LOCAL, AppEnv.CI})


def with_driver(url: str, scheme: str) -> str:
    _, _, remainder = url.partition("://")
    return f"{scheme}://{remainder}"


def ssl_mode_of(url: str) -> str | None:
    for name, value in parse_qsl(urlsplit(url).query, keep_blank_values=True):
        if name in {"sslmode", "ssl"}:
            return value
    return None


def root_certificate_of(url: str) -> str | None:
    for name, value in parse_qsl(urlsplit(url).query, keep_blank_values=True):
        if name == "sslrootcert":
            return value
    return None


def for_asyncpg(url: str) -> str:
    parts = urlsplit(with_driver(url, ASYNCPG_SCHEME))
    verifying = ssl_mode_of(url) in VERIFYING_SSL_MODES
    query: list[tuple[str, str]] = []
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        if name in LIBPQ_ONLY_PARAMETERS or name in CERTIFICATE_PARAMETERS:
            continue
        if verifying and name in {"sslmode", "ssl"}:
            continue
        query.append(("ssl" if name == "sslmode" else name, value))
    return urlunsplit(parts._replace(query=urlencode(query)))


def with_root_certificate(url: str, root_certificate: str) -> str:
    parts = urlsplit(url)
    query = [(name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True) if name != "sslrootcert"]
    query.append(("sslrootcert", root_certificate))
    return urlunsplit(parts._replace(query=urlencode(query)))


def user_name_of(url: str) -> str:
    return unquote(urlsplit(url).username or "")


def verifying_ssl_context(url: str, ca_cert_path: str | None) -> ssl.SSLContext | None:
    mode = ssl_mode_of(url)
    if mode not in VERIFYING_SSL_MODES:
        return None
    root_certificate = ca_cert_path or root_certificate_of(url)
    if root_certificate == SYSTEM_ROOT_CERTIFICATES:
        root_certificate = None
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=root_certificate)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = mode == "verify-full"
    context.verify_mode = ssl.CERT_REQUIRED
    return context


def split_csv(value: object) -> object:
    if isinstance(value, str):
        return tuple(item.strip() for item in value.split(",") if item.strip())
    return value


def blank_as_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def require_https_origin(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in {"", "/"}
    ):
        raise ValueError("must be an HTTPS origin without credentials, path, query or fragment")
    return value.rstrip("/")


def require_web_origin(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in {"", "/"}
    ):
        raise ValueError("must be an HTTP(S) origin without credentials, path, query or fragment")
    return value.rstrip("/")


def require_bot_user_agent(value: str) -> str:
    if BOT_USER_AGENT_PATTERN.fullmatch(value) is None or BOT_CONTACT_PATTERN.search(value) is None:
        raise ValueError("must be printable ASCII of at most 200 characters and name a contact URL as (+https://...)")
    return value


def parse_private_key_pem(value: str) -> bytes:
    text = value.strip()
    if PEM_MARKER not in text:
        try:
            text = base64.b64decode(text, validate=True).decode().strip()
        except (binascii.Error, UnicodeDecodeError):
            raise ValueError("must be a PEM RSA private key, optionally base64 encoded") from None
    pem = text.replace("\\n", "\n").encode()
    try:
        key = load_pem_private_key(pem, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError("must be a PEM RSA private key, optionally base64 encoded") from None
    if not isinstance(key, RSAPrivateKey):
        raise ValueError("must be a PEM RSA private key, optionally base64 encoded")
    return pem


type OptionalSecret = Annotated[SecretStr | None, BeforeValidator(blank_as_none)]
type OptionalText = Annotated[str | None, BeforeValidator(blank_as_none)]
type OptionalPath = Annotated[Path | None, BeforeValidator(blank_as_none)]
type OptionalInt = Annotated[int | None, BeforeValidator(blank_as_none)]


class GroupSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        validate_by_name=True,
        validate_by_alias=True,
    )


class AppSettings(GroupSettings):
    env: AppEnv = Field(default=AppEnv.LOCAL, validation_alias="APP_ENV")
    providers_mode: ProvidersMode = Field(default=ProvidersMode.FAKE, validation_alias="PROVIDERS_MODE")
    role: AppRole = Field(default=AppRole.SERVICE, validation_alias="APP_ROLE")


class DatabaseSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="DATABASE_")

    url: str = Field(default=LOCAL_DATABASE_URL, min_length=1)
    direct_url: OptionalText = None
    migration_url: OptionalSecret = None
    pool_size: int = Field(default=10, ge=1, le=100)
    max_overflow: int = Field(default=10, ge=0, le=100)
    pool_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    pool_recycle_seconds: int = Field(default=1800, ge=60)
    connect_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    statement_cache_size: int = Field(default=100, ge=0)
    health_timeout_seconds: float = Field(default=2.0, gt=0, le=10)
    ca_cert_path: OptionalText = None

    @field_validator("url", "direct_url")
    @classmethod
    def require_postgres_scheme(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(POSTGRES_SCHEMES):
            message = "must be a postgresql:// connection URL"
            raise ValueError(message)
        return value

    @field_validator("migration_url")
    @classmethod
    def require_postgres_owner_scheme(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(POSTGRES_SCHEMES):
            message = "must be a postgresql:// connection URL"
            raise ValueError(message)
        return value

    @property
    def unpooled_url(self) -> str:
        return self.direct_url or self.url

    @property
    def owner_url(self) -> str:
        return self.migration_url.get_secret_value() if self.migration_url is not None else self.unpooled_url

    @property
    def async_url(self) -> str:
        return for_asyncpg(self.url)

    @property
    def direct_async_url(self) -> str:
        return for_asyncpg(self.unpooled_url)

    @property
    def libpq_direct_url(self) -> str:
        return self.with_root_certificate(self.unpooled_url)

    @property
    def libpq_owner_url(self) -> str:
        return self.with_root_certificate(self.owner_url)

    @property
    def sqlalchemy_migration_url(self) -> str:
        return with_driver(self.libpq_owner_url, PSYCOPG_SCHEME)

    @property
    def runtime_user_names(self) -> frozenset[str]:
        return frozenset(user_name_of(url) for url in (self.url, self.unpooled_url))

    @property
    def owner_user_name(self) -> str:
        return user_name_of(self.owner_url)

    @property
    def verifies_server_certificates(self) -> bool:
        return all(ssl_mode_of(url) == "verify-full" for url in (self.url, self.unpooled_url, self.owner_url))

    def with_root_certificate(self, url: str) -> str:
        if ssl_mode_of(url) in VERIFYING_SSL_MODES:
            if self.ca_cert_path:
                return with_root_certificate(url, self.ca_cert_path)
            if root_certificate_of(url) is None:
                return with_root_certificate(url, SYSTEM_ROOT_CERTIFICATES)
        return url

    def ssl_context(self, *, direct: bool = False) -> ssl.SSLContext | None:
        return verifying_ssl_context(self.unpooled_url if direct else self.url, self.ca_cert_path)

    def role_problems(self, *, migrator: bool) -> list[str]:
        if not migrator:
            if self.migration_url is not None:
                return ["DATABASE_MIGRATION_URL is only for APP_ROLE=migrator; runtime processes use the DML-only role"]
            return []
        if self.migration_url is None:
            return ["DATABASE_MIGRATION_URL must be set for APP_ROLE=migrator"]
        if self.owner_user_name in self.runtime_user_names:
            return ["DATABASE_URL and DATABASE_DIRECT_URL must connect as the DML-only runtime role, not the owner"]
        return []


class RedisSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="REDIS_")

    url: str = Field(default=LOCAL_REDIS_URL, min_length=1)
    key_prefix: str = Field(default="mo", pattern=r"^[a-z][a-z0-9_]{0,15}$")
    socket_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    health_timeout_seconds: float = Field(default=1.0, gt=0, le=10)
    auth_token: OptionalSecret = None
    ca_cert_path: OptionalPath = None
    require_tls: bool = False

    @field_validator("url")
    @classmethod
    def require_redis_scheme(cls, value: str) -> str:
        if not value.startswith(("redis://", "rediss://")):
            message = "must be a redis:// or rediss:// URL"
            raise ValueError(message)
        return value

    @field_validator("auth_token")
    @classmethod
    def require_printable_token(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not REDIS_AUTH_TOKEN_PATTERN.fullmatch(value.get_secret_value()):
            message = "must be 16 to 128 printable characters without spaces, quotes, @ or /"
            raise ValueError(message)
        return value

    @property
    def uses_tls(self) -> bool:
        return self.url.startswith("rediss://")

    @property
    def url_has_password(self) -> bool:
        return bool(urlsplit(self.url).password)

    def tls_problems(self) -> list[str]:
        problems: list[str] = []
        if self.require_tls and not self.uses_tls:
            problems.append("REDIS_REQUIRE_TLS refuses a plain redis:// REDIS_URL; use rediss://")
        if self.require_tls and self.auth_token is None and not self.url_has_password:
            problems.append("REDIS_REQUIRE_TLS needs REDIS_AUTH_TOKEN or a password in REDIS_URL")
        if self.ca_cert_path is not None and not self.uses_tls:
            problems.append("REDIS_CA_CERT_PATH needs a rediss:// REDIS_URL")
        if self.ca_cert_path is not None and not self.ca_cert_path.is_file():
            problems.append("REDIS_CA_CERT_PATH must name a readable PEM file")
        return problems


class SecuritySettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="SECURITY_")

    pagination_secret: OptionalSecret = None
    hsts_max_age_seconds: int = Field(default=63_072_000, ge=0)
    idempotency_ttl_seconds: int = Field(default=86_400, ge=60)
    idempotency_lock_seconds: int = Field(default=30, ge=1, le=600)
    require_origin_on_unsafe_methods: bool = False

    @field_validator("pagination_secret")
    @classmethod
    def require_long_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MINIMUM_SECRET_LENGTH:
            message = f"must be at least {MINIMUM_SECRET_LENGTH} characters"
            raise ValueError(message)
        return value


class CorsSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="CORS_")

    allowed_origins: Annotated[tuple[str, ...], NoDecode] = ("http://localhost:3000",)
    max_age_seconds: int = Field(default=600, ge=0, le=86_400)
    origin_guard_exempt_prefixes: Annotated[tuple[str, ...], NoDecode] = (
        "/v1/webhooks",
        "/v1/publishing/callbacks",
        "/v1/oauth/token",
        "/v1/oauth/register",
        "/v1/oauth/revoke",
    )

    @field_validator("allowed_origins", "origin_guard_exempt_prefixes", mode="before")
    @classmethod
    def parse_lists(cls, value: object) -> object:
        return split_csv(value)

    @field_validator("allowed_origins")
    @classmethod
    def normalize_origins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(origin.rstrip("/") for origin in value)
        for origin in normalized:
            if origin == "*" or "*" in origin:
                message = "wildcard origins are not allowed"
                raise ValueError(message)
            if not origin.startswith(("https://", "http://")):
                message = f"origin {origin!r} must start with http:// or https://"
                raise ValueError(message)
        return normalized


class RateLimitRuleOverride(BaseModel):
    limit: int = Field(ge=1)
    window_seconds: int = Field(ge=1)


class RateLimitSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="RATE_LIMIT_")

    enabled: bool = True
    overrides: Annotated[dict[str, list[RateLimitRuleOverride]], NoDecode] = Field(
        default_factory=dict[str, list[RateLimitRuleOverride]]
    )

    @field_validator("overrides", mode="before")
    @classmethod
    def parse_json(cls, value: object) -> object:
        if isinstance(value, str):
            return json.loads(value) if value.strip() else {}
        return value


class StorageSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="STORAGE_")

    endpoint_url: OptionalText = "http://localhost:9000"
    region: str = "ap-south-1"
    bucket: str = Field(default="motionile-local", min_length=3, max_length=63)
    access_key_id: OptionalSecret = None
    secret_access_key: OptionalSecret = None
    public_endpoint_url: OptionalText = None
    force_path_style: bool = True
    presign_ttl_seconds: int = Field(default=900, ge=60, le=604_800)

    @field_validator("public_endpoint_url")
    @classmethod
    def validate_public_endpoint_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("must be an http or https origin without credentials")
        if parts.query or parts.fragment or parts.path not in {"", "/"}:
            raise ValueError("must be an origin without path, query or fragment")
        return value.rstrip("/")


class TurnstileSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="TURNSTILE_")

    secret_key: OptionalSecret = None
    expected_hostnames: Annotated[tuple[str, ...], NoDecode] = ("localhost",)
    verify_url: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    timeout_seconds: float = Field(default=5.0, gt=0, le=30)

    @field_validator("expected_hostnames", mode="before")
    @classmethod
    def parse_list(cls, value: object) -> object:
        return split_csv(value)


class EncryptionSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="ENCRYPTION_")

    keys: Annotated[dict[int, SecretStr], NoDecode] = Field(default_factory=dict[int, SecretStr])

    @field_validator("keys", mode="before")
    @classmethod
    def parse_json(cls, value: object) -> object:
        if isinstance(value, str):
            return json.loads(value) if value.strip() else {}
        return value

    @field_validator("keys")
    @classmethod
    def validate_keys(cls, value: dict[int, SecretStr], info: ValidationInfo) -> dict[int, SecretStr]:
        for version, key in value.items():
            if version < 1:
                message = f"{info.field_name} versions must be positive integers"
                raise ValueError(message)
            try:
                decoded = base64.b64decode(key.get_secret_value(), validate=True)
            except binascii.Error as error:
                message = f"key version {version} is not valid base64"
                raise ValueError(message) from error
            if len(decoded) != AES_256_KEY_BYTES:
                message = f"key version {version} must decode to {AES_256_KEY_BYTES} bytes"
                raise ValueError(message)
        return value


class LoggingSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="LOG_")

    level: LogLevel = LogLevel.INFO
    access_log: bool = True


class OutboundHttpSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="OUTBOUND_HTTP_")

    connect_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    read_timeout_seconds: float = Field(default=15.0, gt=0, le=300)
    max_response_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    max_redirects: int = Field(default=5, ge=0, le=10)


class CatalogSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="CATALOG_")

    revalidation_secret: OptionalSecret = None

    @field_validator("revalidation_secret")
    @classmethod
    def validate_secret(cls, value: SecretStr | None) -> SecretStr | None:
        return SecuritySettings.require_long_secret(value)


class ShareSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="SHARE_")

    internal_secret: OptionalSecret = None

    @field_validator("internal_secret")
    @classmethod
    def validate_secret(cls, value: SecretStr | None) -> SecretStr | None:
        return SecuritySettings.require_long_secret(value)


class AuthSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="AUTH_")

    jwt_keys: Annotated[dict[str, SecretStr], NoDecode] = Field(default_factory=dict[str, SecretStr])
    jwt_current_kid: str = Field(default="local", min_length=1, max_length=64)
    jwt_issuer: str = "https://api.motionile.local"
    jwt_audience: str = "motionile"
    test_access_seconds: int | None = Field(default=None, ge=10, le=900)
    cookie_domain: OptionalText = None
    web_origin: str = "http://localhost:3000"
    api_origin: str = "https://localhost:8000"
    otp_pepper: OptionalSecret = None
    csrf_secret: OptionalSecret = None
    hibp_enabled: bool = True
    google_client_id: OptionalText = None
    google_client_secret: OptionalSecret = None
    github_client_id: OptionalText = None
    github_client_secret: OptionalSecret = None
    microsoft_client_id: OptionalText = None
    microsoft_client_secret: OptionalSecret = None

    @field_validator("jwt_keys", mode="before")
    @classmethod
    def parse_keys(cls, value: object) -> object:
        return json.loads(value) if isinstance(value, str) and value.strip() else value

    @field_validator("jwt_keys")
    @classmethod
    def validate_signing_keys(cls, value: dict[str, SecretStr]) -> dict[str, SecretStr]:
        for kid, key in value.items():
            if not kid or len(kid) > MAX_KEY_ID_LENGTH:
                raise ValueError("JWT key IDs must contain 1 to 64 characters")
            try:
                raw = base64.b64decode(key.get_secret_value(), validate=True)
            except binascii.Error as error:
                raise ValueError("JWT keys must be base64 Ed25519 seeds") from error
            if len(raw) != AES_256_KEY_BYTES:
                raise ValueError("JWT keys must decode to 32-byte Ed25519 seeds")
        return value

    @model_validator(mode="after")
    def require_selected_key(self) -> Self:
        if self.jwt_keys and self.jwt_current_kid not in self.jwt_keys:
            raise ValueError("AUTH_JWT_CURRENT_KID must select a configured key")
        return self

    @field_validator("web_origin", "api_origin", "jwt_issuer")
    @classmethod
    def require_origin(cls, value: str) -> str:
        parts = urlsplit(value)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.netloc
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or parts.path not in {"", "/"}
        ):
            raise ValueError("must be an HTTP(S) origin without credentials, path, query or fragment")
        return value.rstrip("/")

    @field_validator("otp_pepper", "csrf_secret")
    @classmethod
    def validate_secret(cls, value: SecretStr | None) -> SecretStr | None:
        return SecuritySettings.require_long_secret(value)

    def secret(self, purpose: str) -> bytes:
        selected = self.otp_pepper if purpose == "otp" else self.csrf_secret
        if selected is not None:
            return selected.get_secret_value().encode()
        return f"motionile-local-{purpose}-not-for-deployment".encode()

    @property
    def access_seconds(self) -> int:
        return self.test_access_seconds or 900


class BillingSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="BILLING_")

    razorpay_key_id: OptionalText = None
    razorpay_key_secret: OptionalSecret = None
    razorpay_webhook_secret: OptionalSecret = None
    razorpay_api_base_url: str = RAZORPAY_API_BASE_URL
    order_expiry_seconds: int = Field(default=7_200, ge=900, le=86_400)
    subscription_total_count: int = Field(default=120, ge=1, le=1_000)
    expiry_reminder_lead_days: int = Field(default=7, ge=1, le=60)
    reservation_ttl_seconds: int = Field(default=3_600, ge=60, le=86_400)
    webhook_max_attempts: int = Field(default=10, ge=1, le=50)
    reconciliation_pending_after_seconds: int = Field(default=1_800, ge=60, le=86_400)
    report_storage_prefix: str = Field(default="billing/reconciliation", max_length=100, pattern=REPORT_PREFIX_PATTERN)

    @field_validator("razorpay_api_base_url")
    @classmethod
    def validate_api_base_url(cls, value: str) -> str:
        return require_https_origin(value)


class RenderSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="RENDER_", env_ignore_empty=True)

    fps: int = Field(default=30, ge=24, le=60)
    x264_crf: int = Field(default=20, ge=0, le=51)
    x264_preset: X264Preset = "veryfast"
    parallel_pages: OptionalInt = None
    chunk_seconds: int = Field(default=5, ge=1, le=30)
    scene_padding_ms: int = Field(default=400, ge=0, le=2_000)
    tail_ms: int = Field(default=1_000, ge=0, le=5_000)
    max_duration_ms: int = Field(default=120_000, ge=1_000, le=120_000)
    poster_ms: int = Field(default=2_000, ge=0, le=120_000)
    page_load_timeout_seconds: int = Field(default=15, ge=1, le=300)
    ready_timeout_seconds: int = Field(default=15, ge=1, le=300)
    frame_timeout_seconds: int = Field(default=10, ge=1, le=120)
    stage_timeout_seconds: int = Field(default=1_800, ge=60, le=14_400)
    stall_seconds: int = Field(default=900, ge=60, le=86_400)
    preview_max_wait_seconds: int = Field(default=3_600, ge=300, le=86_400)
    min_free_disk_mb: int = Field(default=2_048, ge=0, le=1_048_576)
    browser_memory_mb: int = Field(default=768, ge=128, le=16_384)
    work_directory: OptionalPath = None
    golden_directory: OptionalPath = None
    ffmpeg_path: str = Field(default="ffmpeg", min_length=1, max_length=1_024)
    ffprobe_path: str = Field(default="ffprobe", min_length=1, max_length=1_024)
    max_libraries_per_scene: int = Field(default=3, ge=0, le=10)
    max_library_bytes: int = Field(default=6_291_456, ge=0, le=67_108_864)
    webgl_parallel_pages: int = Field(default=2, ge=1, le=MAX_RENDER_PAGES)
    webgl_page_memory_mb: int = Field(default=512, ge=128, le=16_384)
    max_draw_calls: int = Field(default=400, ge=1, le=100_000)
    max_triangles: int = Field(default=1_500_000, ge=1, le=100_000_000)
    max_texture_bytes: int = Field(default=268_435_456, ge=1_048_576, le=4_294_967_296)
    max_pixi_objects: int = Field(default=20_000, ge=1, le=1_000_000)
    max_runtime_asset_bytes: int = Field(default=16_777_216, ge=0, le=268_435_456)

    @field_validator("parallel_pages")
    @classmethod
    def bound_parallel_pages(cls, value: int | None) -> int | None:
        if value is not None and not 1 <= value <= MAX_RENDER_PAGES:
            raise ValueError(f"must be between 1 and {MAX_RENDER_PAGES}")
        return value


class AudioSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="AUDIO_", env_ignore_empty=True)

    tts_provider: AudioProviderName = "elevenlabs"
    transcriber: AudioProviderName = "elevenlabs"

    @property
    def providers(self) -> frozenset[str]:
        return frozenset({self.tts_provider, self.transcriber})


class ElevenLabsSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="ELEVENLABS_", env_ignore_empty=True)

    api_key: OptionalSecret = None
    api_base_url: str = ELEVENLABS_API_BASE_URL
    tts_model: str = Field(default="eleven_multilingual_v2", min_length=1, max_length=100)
    stt_model: str = Field(default="scribe_v1", min_length=1, max_length=100)
    output_format: str = Field(default="mp3_44100_128", pattern=r"^[a-z0-9_]{1,50}$")
    cost_micros_per_1k_chars: int = Field(default=180_000, ge=0, le=100_000_000)

    @field_validator("api_base_url")
    @classmethod
    def validate_api_base_url(cls, value: str) -> str:
        return require_https_origin(value)


class OpenAISettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="OPENAI_", env_ignore_empty=True)

    api_key: OptionalSecret = None
    api_base_url: str = OPENAI_API_BASE_URL
    tts_model: str = Field(default="gpt-4o-mini-tts", min_length=1, max_length=100)
    transcribe_model: str = Field(default="whisper-1", min_length=1, max_length=100)
    cost_micros_per_1k_chars: int = Field(default=15_000, ge=0, le=100_000_000)

    @field_validator("api_base_url")
    @classmethod
    def validate_api_base_url(cls, value: str) -> str:
        return require_https_origin(value)


class MediaSettings(GroupSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    delivery_mode: MediaDeliveryMode = Field(
        default=MediaDeliveryMode.PRESIGNED, validation_alias="MEDIA_DELIVERY_MODE"
    )
    cdn_domain: OptionalText = Field(default=None, validation_alias="CDN_DOMAIN")
    cloudfront_key_pair_id: OptionalText = Field(default=None, validation_alias="CLOUDFRONT_KEY_PAIR_ID")
    cloudfront_private_key: OptionalSecret = Field(default=None, validation_alias="CLOUDFRONT_PRIVATE_KEY")
    cookie_domain: OptionalText = Field(default=None, validation_alias="MEDIA_COOKIE_DOMAIN")
    cookie_ttl_seconds: int = Field(default=3_600, ge=60, le=3_600, validation_alias="MEDIA_COOKIE_TTL_SECONDS")
    signed_url_ttl_seconds: int = Field(default=900, ge=60, le=3_600, validation_alias="MEDIA_SIGNED_URL_TTL_SECONDS")

    @field_validator("cdn_domain")
    @classmethod
    def require_bare_host_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if HOST_NAME_PATTERN.fullmatch(normalized) is None:
            raise ValueError("must be a bare host name without scheme, port or path")
        return normalized

    @field_validator("cloudfront_key_pair_id")
    @classmethod
    def require_key_pair_id(cls, value: str | None) -> str | None:
        if value is not None and re.fullmatch(r"[A-Za-z0-9]{1,64}", value) is None:
            raise ValueError("must contain 1 to 64 letters and digits")
        return value

    @field_validator("cloudfront_private_key")
    @classmethod
    def require_rsa_private_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            parse_private_key_pem(value.get_secret_value())
        return value

    @property
    def private_key_pem(self) -> bytes | None:
        if self.cloudfront_private_key is None:
            return None
        return parse_private_key_pem(self.cloudfront_private_key.get_secret_value())


class VoicesSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="VOICES_", env_ignore_empty=True)

    consent_match_threshold: float = Field(default=0.85, ge=0.5, le=1)
    sample_min_total_seconds: int = Field(default=30, ge=5, le=600)
    sample_max_total_seconds: int = Field(default=300, ge=30, le=1_800)
    sample_max_bytes: int = Field(default=26_214_400, ge=1_048_576, le=268_435_456)
    consent_max_seconds: int = Field(default=30, ge=3, le=120)
    consent_min_seconds: int = Field(default=3, ge=1, le=60)
    attempt_ttl_seconds: int = Field(default=3_600, ge=300, le=86_400)

    @model_validator(mode="after")
    def require_ordered_bounds(self) -> Self:
        if self.sample_min_total_seconds > self.sample_max_total_seconds:
            raise ValueError("VOICES_SAMPLE_MIN_TOTAL_SECONDS must not exceed VOICES_SAMPLE_MAX_TOTAL_SECONDS")
        if self.consent_min_seconds > self.consent_max_seconds:
            raise ValueError("VOICES_CONSENT_MIN_SECONDS must not exceed VOICES_CONSENT_MAX_SECONDS")
        return self


class AiSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="AI_", env_ignore_empty=True, hide_input_in_errors=True)

    anthropic_api_key: OptionalSecret = None
    langfuse_public_key: OptionalSecret = None
    langfuse_secret_key: OptionalSecret = None
    langfuse_host: str = LANGFUSE_DEFAULT_HOST
    langfuse_project_id: OptionalText = None
    embedding_model: str = Field(
        default="text-embedding-3-small", min_length=1, max_length=100, validation_alias="EMBEDDING_MODEL"
    )
    embedding_dimensions: int = Field(default=1_536, ge=64, le=4_096, validation_alias="EMBEDDING_DIMENSIONS")
    fixtures_directory: OptionalPath = None

    @field_validator("langfuse_host")
    @classmethod
    def validate_langfuse_host(cls, value: str) -> str:
        return require_https_origin(value)

    @property
    def tracing_enabled(self) -> bool:
        return self.langfuse_public_key is not None and self.langfuse_secret_key is not None


class SearchSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="SEARCH_", env_ignore_empty=True, hide_input_in_errors=True)

    provider: SearchProviderName = "fake"
    tavily_api_key: OptionalSecret = None
    exa_api_key: OptionalSecret = None
    user_agent: str = DEFAULT_BOT_USER_AGENT

    @field_validator("user_agent")
    @classmethod
    def validate_user_agent(cls, value: str) -> str:
        return require_bot_user_agent(value)

    @property
    def api_key(self) -> SecretStr | None:
        if self.provider == "tavily":
            return self.tavily_api_key
        if self.provider == "exa":
            return self.exa_api_key
        return None


class KnowledgeSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="KNOWLEDGE_", env_ignore_empty=True)

    user_agent: str = DEFAULT_BOT_USER_AGENT
    allow_private_fetch_for_tests: bool = False

    @field_validator("user_agent")
    @classmethod
    def validate_user_agent(cls, value: str) -> str:
        return require_bot_user_agent(value)


class InjectionModelEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str = Field(pattern=INJECTION_MODEL_ID_PATTERN)
    sha256: str = Field(pattern=SHA256_HEX_PATTERN)
    passed: bool


class InjectionModelManifest(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    models: list[InjectionModelEntry] = Field(min_length=1, max_length=8)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(HASH_BLOCK_BYTES), b""):
            digest.update(block)
    return digest.hexdigest()


def injection_model_problems(directory: Path) -> list[str]:
    parity = directory / INJECTION_PARITY_FILE
    if not parity.is_file():
        return [f"SAFETY_INJECTION_MODEL_DIR must contain {INJECTION_PARITY_FILE}"]
    try:
        manifest = InjectionModelManifest.model_validate_json(parity.read_bytes())
    except ValidationError:
        return [f"SAFETY_INJECTION_MODEL_DIR/{INJECTION_PARITY_FILE} is not a valid parity record"]
    problems: list[str] = []
    passed = [entry for entry in manifest.models if entry.passed]
    if not passed:
        problems.append("no prompt-injection model in SAFETY_INJECTION_MODEL_DIR passed its parity gate")
    for entry in passed:
        model = directory / entry.id / INJECTION_MODEL_FILE
        if not (directory / entry.id / INJECTION_TOKENIZER_FILE).is_file() or not model.is_file():
            problems.append(f"prompt-injection model {entry.id} is missing its model or tokenizer file")
        elif file_sha256(model) != entry.sha256:
            problems.append(f"prompt-injection model {entry.id} does not match the SHA-256 in its parity record")
    return problems


def require_host_name(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if HOST_NAME_PATTERN.fullmatch(normalized) is None:
        raise ValueError("must be a bare host name without scheme, port or path")
    return normalized


def normalized_pem(value: str) -> bytes:
    return value.replace("\\n", "\n").strip().encode()


def load_certificate_chain(value: str) -> list[x509.Certificate]:
    pem = normalized_pem(value)
    if CERTIFICATE_MARKER not in pem:
        raise ValueError("must be PEM certificates")
    try:
        return x509.load_pem_x509_certificates(pem)
    except ValueError:
        raise ValueError("must be PEM certificates") from None


class SafetySettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="SAFETY_", env_ignore_empty=True, hide_input_in_errors=True)

    fail_closed: bool = True
    moderation_provider: ModerationProviderName = "openai"
    moderation_model: str = Field(default=DEFAULT_MODERATION_MODEL, pattern=PROVIDER_MODEL_PATTERN)
    injection_model_dir: Path = DEFAULT_INJECTION_MODEL_DIR
    injection_threads: int = Field(default=2, ge=1, le=16)
    child_safety_provider: ChildSafetyProviderName = "none"
    hive_csam_key: OptionalSecret = None
    hive_callback_secret: OptionalSecret = None
    clamd_host: OptionalText = None
    clamd_port: int = Field(default=3310, ge=1, le=65535)
    clamd_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    parser_memory_mib: int = Field(default=1024, ge=128, le=8192)
    parser_cpu_seconds: int = Field(default=20, ge=1, le=300)
    parser_wall_seconds: int = Field(default=30, ge=1, le=600)

    @field_validator("clamd_host")
    @classmethod
    def validate_clamd_host(cls, value: str | None) -> str | None:
        return require_host_name(value)

    @field_validator("hive_callback_secret")
    @classmethod
    def validate_callback_secret(cls, value: SecretStr | None) -> SecretStr | None:
        return SecuritySettings.require_long_secret(value)

    @model_validator(mode="after")
    def require_wall_clock_above_cpu(self) -> Self:
        if self.parser_wall_seconds < self.parser_cpu_seconds:
            raise ValueError("SAFETY_PARSER_WALL_SECONDS must not be below SAFETY_PARSER_CPU_SECONDS")
        return self

    @property
    def child_safety_configured(self) -> bool:
        return self.child_safety_provider != "none"


class ImagesSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="IMAGES_", env_ignore_empty=True, hide_input_in_errors=True)

    openai_model: str = Field(default=DEFAULT_OPENAI_IMAGE_MODEL, pattern=PROVIDER_MODEL_PATTERN)
    second_provider: SecondImageProviderName = "none"
    bfl_api_key: OptionalSecret = None
    gemini_api_key: OptionalSecret = None
    cost_fallback_micros_usd: int = Field(default=60_000, ge=0, le=10_000_000)


class StockSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="STOCK_", env_ignore_empty=True, hide_input_in_errors=True)

    pixabay_api_key: OptionalSecret = None
    pexels_api_key: OptionalSecret = None

    @property
    def configured_providers(self) -> tuple[str, ...]:
        keys = {"pixabay": self.pixabay_api_key, "pexels": self.pexels_api_key}
        return tuple(name for name, key in keys.items() if key is not None)


class ProvenanceSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="PROVENANCE_", env_ignore_empty=True, hide_input_in_errors=True)

    enabled: bool = True
    signer: ProvenanceSignerName = "local"
    kms_key_arn: OptionalText = None
    cert_chain_pem: OptionalText = None
    local_private_key_pem: OptionalSecret = None
    tsa_url: OptionalText = None
    trust_anchors_pem: OptionalText = None

    @field_validator("kms_key_arn")
    @classmethod
    def validate_kms_key_arn(cls, value: str | None) -> str | None:
        if value is not None and KMS_KEY_ARN_PATTERN.fullmatch(value) is None:
            raise ValueError("must be a KMS key or alias ARN such as arn:aws:kms:<region>:<account>:key/<id>")
        return value

    @field_validator("cert_chain_pem")
    @classmethod
    def validate_certificate_chain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        chain = load_certificate_chain(value)
        if len(chain) < MIN_SIGNING_CHAIN_LENGTH:
            raise ValueError("must hold the signing certificate followed by its issuing certificates")
        if chain[0].issuer == chain[0].subject:
            raise ValueError("the signing certificate must not be self-signed")
        return value

    @field_validator("trust_anchors_pem")
    @classmethod
    def validate_trust_anchors(cls, value: str | None) -> str | None:
        if value is not None:
            load_certificate_chain(value)
        return value

    @field_validator("local_private_key_pem")
    @classmethod
    def validate_local_private_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        pem = normalized_pem(value.get_secret_value())
        try:
            key = load_pem_private_key(pem, password=None)
        except (ValueError, TypeError, UnsupportedAlgorithm):
            raise ValueError("must be a PEM EC P-256 private key") from None
        if not isinstance(key, EllipticCurvePrivateKey) or not isinstance(key.curve, SECP256R1):
            raise ValueError("must be a PEM EC P-256 private key")
        return value

    @field_validator("tsa_url")
    @classmethod
    def validate_tsa_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("must be an http or https URL without credentials")
        return value

    @property
    def certificate_chain(self) -> bytes | None:
        if self.cert_chain_pem is None:
            return None
        return normalized_pem(self.cert_chain_pem)

    @property
    def trust_anchors(self) -> bytes | None:
        if self.trust_anchors_pem is None:
            return None
        return normalized_pem(self.trust_anchors_pem)


class NotificationSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="NOTIFICATIONS_")

    email_backend: str = Field(default="smtp", pattern="^(ses|smtp)$")
    sender: str = "Motionile <hello@motionile.local>"
    ses_region: str = "ap-south-1"
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_username: OptionalText = None
    smtp_password: OptionalSecret = None
    smtp_starttls: bool = False
    whatsapp_token: OptionalSecret = None
    whatsapp_phone_number_id: OptionalText = None
    whatsapp_template: str = "motionile_authentication"
    whatsapp_notice_template: str = "motionile_security_notice"
    ses_configuration_set: OptionalText = Field(default=None, validation_alias="SES_CONFIGURATION_SET")
    ses_notifications_topic_arn: OptionalText = Field(default=None, validation_alias="SES_NOTIFICATIONS_TOPIC_ARN")
    whatsapp_language: str = "en_US"
    whatsapp_api_version: str = "v23.0"

    @field_validator("ses_notifications_topic_arn")
    @classmethod
    def validate_topic_arn(cls, value: str | None) -> str | None:
        if value is not None and SNS_TOPIC_ARN_PATTERN.fullmatch(value) is None:
            raise ValueError("must be an SNS topic ARN such as arn:aws:sns:<region>:<account>:<name>")
        return value

    @property
    def ses_notifications_region(self) -> str | None:
        arn = self.ses_notifications_topic_arn
        return arn.split(":")[3] if arn is not None else None


@dataclass(frozen=True, slots=True)
class ClientPair:
    id_name: str
    secret_name: str
    client_id: str | None
    client_secret: SecretStr | None


@dataclass(frozen=True, slots=True)
class OAuthClientCredentials:
    client_id: str
    client_secret: SecretStr


class PublishingSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="PUBLISHING_", env_ignore_empty=True, hide_input_in_errors=True)

    oauth_redirect_base: OptionalText = None
    test_origins: Annotated[tuple[str, ...], NoDecode] = ()
    fake_providers: bool = False
    graph_api_version: str = Field(default="v26.0", pattern=GRAPH_API_VERSION_PATTERN)
    youtube_api_audited: bool = False
    tiktok_api_audited: bool = False
    pull_url_ttl_seconds: int = Field(default=3_600, ge=300, le=21_600)
    google_client_id: OptionalText = None
    google_client_secret: OptionalSecret = None
    linkedin_client_id: OptionalText = None
    linkedin_client_secret: OptionalSecret = None
    linkedin_pages_client_id: OptionalText = None
    linkedin_pages_client_secret: OptionalSecret = None
    facebook_app_id: OptionalText = None
    facebook_app_secret: OptionalSecret = None
    facebook_login_config_id: OptionalText = None
    threads_app_id: OptionalText = None
    threads_app_secret: OptionalSecret = None
    x_client_id: OptionalText = None
    x_client_secret: OptionalSecret = None
    tiktok_client_key: OptionalText = None
    tiktok_client_secret: OptionalSecret = None

    @field_validator("test_origins", mode="before")
    @classmethod
    def parse_test_origins(cls, value: object) -> object:
        return split_csv(value)

    @field_validator("oauth_redirect_base")
    @classmethod
    def validate_redirect_base(cls, value: str | None) -> str | None:
        return require_https_origin(value) if value is not None else None

    def client_pairs(self) -> dict[str, ClientPair]:
        return {
            "google": ClientPair(
                "PUBLISHING_GOOGLE_CLIENT_ID",
                "PUBLISHING_GOOGLE_CLIENT_SECRET",
                self.google_client_id,
                self.google_client_secret,
            ),
            "linkedin": ClientPair(
                "PUBLISHING_LINKEDIN_CLIENT_ID",
                "PUBLISHING_LINKEDIN_CLIENT_SECRET",
                self.linkedin_client_id,
                self.linkedin_client_secret,
            ),
            "linkedin_pages": ClientPair(
                "PUBLISHING_LINKEDIN_PAGES_CLIENT_ID",
                "PUBLISHING_LINKEDIN_PAGES_CLIENT_SECRET",
                self.linkedin_pages_client_id,
                self.linkedin_pages_client_secret,
            ),
            "facebook": ClientPair(
                "PUBLISHING_FACEBOOK_APP_ID",
                "PUBLISHING_FACEBOOK_APP_SECRET",
                self.facebook_app_id,
                self.facebook_app_secret,
            ),
            "threads": ClientPair(
                "PUBLISHING_THREADS_APP_ID",
                "PUBLISHING_THREADS_APP_SECRET",
                self.threads_app_id,
                self.threads_app_secret,
            ),
            "x": ClientPair(
                "PUBLISHING_X_CLIENT_ID", "PUBLISHING_X_CLIENT_SECRET", self.x_client_id, self.x_client_secret
            ),
            "tiktok": ClientPair(
                "PUBLISHING_TIKTOK_CLIENT_KEY",
                "PUBLISHING_TIKTOK_CLIENT_SECRET",
                self.tiktok_client_key,
                self.tiktok_client_secret,
            ),
        }

    def credentials_for(self, platform: str) -> OAuthClientCredentials | None:
        group = PUBLISHING_CLIENT_GROUPS.get(platform)
        if group is None:
            return None
        pair = self.client_pairs()[group]
        if pair.client_id is None or pair.client_secret is None:
            return None
        return OAuthClientCredentials(client_id=pair.client_id, client_secret=pair.client_secret)

    def incomplete_clients(self) -> list[str]:
        problems: list[str] = []
        for pair in self.client_pairs().values():
            if (pair.client_id is None) != (pair.client_secret is None):
                problems.append(f"{pair.id_name} and {pair.secret_name} must be set together")
        return problems


def canonical_resource_url(value: str) -> str:
    parts = urlsplit(value.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if (
        scheme not in {"http", "https"}
        or not host
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or not parts.path.strip("/")
    ):
        raise ValueError("must be an HTTP(S) URL with a path and without credentials, query or fragment")
    default_port = 443 if scheme == "https" else 80
    netloc = f"[{host}]" if ":" in host else host
    if parts.port is not None and parts.port != default_port:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((scheme, netloc, parts.path.rstrip("/"), "", ""))


class McpSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="MCP_", env_ignore_empty=True)

    resource_url: str = "https://mcp.localhost/mcp"
    verified_client_ids: Annotated[tuple[str, ...], NoDecode] = DEFAULT_VERIFIED_MCP_CLIENT_IDS
    allowed_origins: Annotated[tuple[str, ...], NoDecode] = ()
    allowed_hosts: Annotated[tuple[str, ...], NoDecode] = ()
    max_request_bytes: int = Field(default=DEFAULT_MCP_MAX_REQUEST_BYTES, ge=64 * 1024, le=16 * 1024 * 1024)
    request_state_keys: Annotated[tuple[SecretStr, ...], NoDecode] = ()
    max_listen_streams_per_user: int = Field(default=3, ge=1, le=20)

    @field_validator("resource_url")
    @classmethod
    def validate_resource_url(cls, value: str) -> str:
        return canonical_resource_url(value)

    @field_validator("allowed_origins", "allowed_hosts", "request_state_keys", mode="before")
    @classmethod
    def parse_mcp_lists(cls, value: object) -> object:
        return split_csv(value)

    @field_validator("allowed_origins")
    @classmethod
    def validate_allowed_origins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(require_web_origin(origin) for origin in value)

    @field_validator("allowed_hosts")
    @classmethod
    def validate_allowed_hosts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for host in value:
            if MCP_HOST_PATTERN.fullmatch(host) is None:
                raise ValueError("MCP allowed hosts are host names with an optional port or :*")
        return value

    @field_validator("request_state_keys")
    @classmethod
    def validate_request_state_keys(cls, value: tuple[SecretStr, ...]) -> tuple[SecretStr, ...]:
        for key in value:
            if len(key.get_secret_value().encode()) < MINIMUM_SECRET_LENGTH:
                raise ValueError(f"MCP request state keys must be at least {MINIMUM_SECRET_LENGTH} bytes")
        return value

    @property
    def host(self) -> str:
        return urlsplit(self.resource_url).netloc

    @property
    def origin(self) -> str:
        parts = urlsplit(self.resource_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def transport_hosts(self) -> tuple[str, ...]:
        return self.allowed_hosts or (self.host,)

    @field_validator("verified_client_ids", mode="before")
    @classmethod
    def parse_verified_clients(cls, value: object) -> object:
        return split_csv(value)

    @field_validator("verified_client_ids")
    @classmethod
    def validate_verified_clients(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for client_id in value:
            if not 1 <= len(client_id) <= MAX_CLIENT_ID_LENGTH:
                raise ValueError("verified MCP client IDs must contain 1 to 2048 characters")
        return value


class OAuthServerSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="OAUTH_", env_ignore_empty=True)

    access_token_seconds: int = Field(default=3_600, ge=300, le=86_400)
    refresh_idle_days: int = Field(default=30, ge=1, le=365)
    grant_days: int = Field(default=90, ge=1, le=365)
    consent_url: OptionalText = None
    require_resource_on_refresh: bool = False

    @field_validator("consent_url")
    @classmethod
    def validate_consent_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.netloc or parts.query or parts.fragment:
            raise ValueError("must be an HTTP(S) URL without query or fragment")
        return value

    @model_validator(mode="after")
    def require_idle_within_grant(self) -> Self:
        if self.refresh_idle_days > self.grant_days:
            raise ValueError("OAUTH_REFRESH_IDLE_DAYS must not exceed OAUTH_GRANT_DAYS")
        return self


class ObservabilitySettings(GroupSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    release_version: str = Field(
        default=DEVELOPMENT_RELEASE_VERSION, pattern=RELEASE_VERSION_PATTERN, validation_alias="RELEASE_VERSION"
    )
    metrics_emf_enabled: bool = Field(default=False, validation_alias="METRICS_EMF_ENABLED")
    sentry_dsn: OptionalSecret = Field(default=None, validation_alias="SENTRY_DSN")
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0, le=1, validation_alias="SENTRY_TRACES_SAMPLE_RATE")

    @field_validator("sentry_dsn")
    @classmethod
    def require_https_dsn(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        parts = urlsplit(value.get_secret_value())
        if parts.scheme != "https" or not parts.hostname or not parts.username or not parts.path.strip("/"):
            raise ValueError("must be an https DSN of the form https://<key>@<host>/<project>")
        return value

    @property
    def error_tracking_enabled(self) -> bool:
        return self.sentry_dsn is not None


class TaskQueueSettings(GroupSettings):
    model_config = SettingsConfigDict(env_prefix="TASKS_")

    stalled_generation_seconds: int = Field(default=300, ge=300, le=7_200)
    stalled_render_seconds: int = Field(default=600, ge=600, le=7_200)


class ProcessEnvironment(GroupSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    path: OptionalText = Field(default=None, validation_alias="PATH")
    home: OptionalText = Field(default=None, validation_alias="HOME")
    system_root: OptionalText = Field(default=None, validation_alias="SYSTEMROOT")
    temp: OptionalText = Field(default=None, validation_alias="TEMP")
    tmp: OptionalText = Field(default=None, validation_alias="TMP")
    tmpdir: OptionalText = Field(default=None, validation_alias="TMPDIR")


class Settings(BaseModel):
    model_config = {"frozen": True}

    auth: AuthSettings = Field(default_factory=AuthSettings)
    notifications: NotificationSettings = Field(default_factory=NotificationSettings)
    app: AppSettings = Field(default_factory=AppSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    cors: CorsSettings = Field(default_factory=CorsSettings)
    rate_limit: RateLimitSettings = Field(default_factory=RateLimitSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    turnstile: TurnstileSettings = Field(default_factory=TurnstileSettings)
    encryption: EncryptionSettings = Field(default_factory=EncryptionSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    outbound_http: OutboundHttpSettings = Field(default_factory=OutboundHttpSettings)
    catalog: CatalogSettings = Field(default_factory=CatalogSettings)
    share: ShareSettings = Field(default_factory=ShareSettings)
    billing: BillingSettings = Field(default_factory=BillingSettings)
    render: RenderSettings = Field(default_factory=RenderSettings)
    audio: AudioSettings = Field(default_factory=AudioSettings)
    elevenlabs: ElevenLabsSettings = Field(default_factory=ElevenLabsSettings)
    openai: OpenAISettings = Field(default_factory=OpenAISettings)
    media: MediaSettings = Field(default_factory=MediaSettings)
    voices: VoicesSettings = Field(default_factory=VoicesSettings)
    ai: AiSettings = Field(default_factory=AiSettings)
    search: SearchSettings = Field(default_factory=SearchSettings)
    knowledge: KnowledgeSettings = Field(default_factory=KnowledgeSettings)
    safety: SafetySettings = Field(default_factory=SafetySettings)
    images: ImagesSettings = Field(default_factory=ImagesSettings)
    stock: StockSettings = Field(default_factory=StockSettings)
    provenance: ProvenanceSettings = Field(default_factory=ProvenanceSettings)
    publishing: PublishingSettings = Field(default_factory=PublishingSettings)
    mcp: McpSettings = Field(default_factory=McpSettings)
    oauth_server: OAuthServerSettings = Field(default_factory=OAuthServerSettings)
    observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)
    tasks: TaskQueueSettings = Field(default_factory=TaskQueueSettings)
    process_environment: ProcessEnvironment = Field(default_factory=ProcessEnvironment)

    @model_validator(mode="after")
    def require_safe_values_when_deployed(self) -> Self:
        if self.auth.test_access_seconds is not None and (
            self.app.env not in TEST_ROUTE_ENVIRONMENTS or self.app.providers_mode is not ProvidersMode.FAKE
        ):
            raise ValueError("AUTH_TEST_ACCESS_SECONDS requires local or CI with fake providers")
        if self.knowledge.allow_private_fetch_for_tests and (
            self.app.env not in TEST_ROUTE_ENVIRONMENTS or self.app.providers_mode is not ProvidersMode.FAKE
        ):
            raise ValueError("KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS requires local or CI with fake providers")
        if self.publishing.test_origins and (
            self.app.env not in TEST_ROUTE_ENVIRONMENTS or self.app.providers_mode is not ProvidersMode.FAKE
        ):
            raise ValueError("PUBLISHING_TEST_ORIGINS requires local or CI with fake providers")
        if self.publishing.fake_providers and (
            self.app.env not in TEST_ROUTE_ENVIRONMENTS or self.app.providers_mode is not ProvidersMode.FAKE
        ):
            raise ValueError("PUBLISHING_FAKE_PROVIDERS requires local or CI with fake providers")
        if (
            "provider" in self.search.model_fields_set
            and self.search.provider == "fake"
            and self.app.providers_mode is not ProvidersMode.FAKE
        ):
            raise ValueError("SEARCH_PROVIDER=fake requires PROVIDERS_MODE=fake")
        if self.tasks.stalled_render_seconds >= self.render.stall_seconds:
            raise ValueError("TASKS_STALLED_RENDER_SECONDS must stay below RENDER_STALL_SECONDS")
        if self.app.providers_mode is not ProvidersMode.FAKE:
            if self.safety.moderation_provider == "fake":
                raise ValueError("SAFETY_MODERATION_PROVIDER=fake requires PROVIDERS_MODE=fake")
            if self.safety.child_safety_provider == "fake":
                raise ValueError("SAFETY_CHILD_SAFETY_PROVIDER=fake requires PROVIDERS_MODE=fake")
        if self.app.env not in DEPLOYED_ENVIRONMENTS:
            return self
        problems = list(self.deployment_problems())
        if problems:
            message = f"unsafe configuration for {self.app.env}: " + "; ".join(problems)
            raise ValueError(message)
        return self

    def deployment_problems(self) -> list[str]:
        problems: list[str] = []
        if self.app.providers_mode is not ProvidersMode.LIVE:
            problems.append("PROVIDERS_MODE must be live")
        if "url" not in self.database.model_fields_set:
            problems.append("DATABASE_URL must be set")
        elif not self.database.verifies_server_certificates:
            problems.append("DATABASE_URL, DATABASE_DIRECT_URL and DATABASE_MIGRATION_URL must use sslmode=verify-full")
        problems.extend(self.database.role_problems(migrator=self.app.role is AppRole.MIGRATOR))
        if "url" not in self.redis.model_fields_set:
            problems.append("REDIS_URL must be set")
        problems.extend(self.redis.tls_problems())
        if not self.encryption.keys:
            problems.append("ENCRYPTION_KEYS must be set")
        if "bucket" not in self.storage.model_fields_set:
            problems.append("STORAGE_BUCKET must be set")
        if self.app.role in SERVICE_CHECKED_ROLES:
            problems.extend(self.service_deployment_problems())
        problems.extend(self.audio_deployment_problems())
        problems.extend(self.media_deployment_problems())
        if self.app.role in SERVICE_CHECKED_ROLES:
            problems.extend(self.ai_deployment_problems())
            problems.extend(self.search_deployment_problems())
            problems.extend(self.publishing_deployment_problems())
            problems.extend(self.safety_deployment_problems())
            problems.extend(self.images_deployment_problems())
        if self.app.role is AppRole.RENDER_WORKER:
            problems.extend(self.provenance_deployment_problems())
        return problems

    def safety_deployment_problems(self) -> list[str]:
        safety = self.safety
        problems: list[str] = []
        if self.app.env is AppEnv.PRODUCTION and not safety.fail_closed:
            problems.append("SAFETY_FAIL_CLOSED must be true in production")
        if safety.moderation_provider != "openai":
            problems.append("SAFETY_MODERATION_PROVIDER must be openai")
        if safety.clamd_host is None:
            problems.append("SAFETY_CLAMD_HOST must be set")
        if safety.child_safety_provider == "hive" and (
            safety.hive_csam_key is None or safety.hive_callback_secret is None
        ):
            problems.append("SAFETY_HIVE_CSAM_KEY and SAFETY_HIVE_CALLBACK_SECRET must be set for the hive provider")
        problems.extend(injection_model_problems(safety.injection_model_dir))
        return problems

    def images_deployment_problems(self) -> list[str]:
        provider = self.images.second_provider
        if provider == "bfl" and self.images.bfl_api_key is None:
            return ["IMAGES_BFL_API_KEY must be set for IMAGES_SECOND_PROVIDER=bfl"]
        if provider == "gemini" and self.images.gemini_api_key is None:
            return ["IMAGES_GEMINI_API_KEY must be set for IMAGES_SECOND_PROVIDER=gemini"]
        return []

    def provenance_deployment_problems(self) -> list[str]:
        provenance = self.provenance
        if not provenance.enabled:
            return ["PROVENANCE_ENABLED must be true in production"] if self.app.env is AppEnv.PRODUCTION else []
        problems: list[str] = []
        if provenance.signer != "kms":
            problems.append("PROVENANCE_SIGNER must be kms")
        if provenance.kms_key_arn is None:
            problems.append("PROVENANCE_KMS_KEY_ARN must be set")
        if provenance.cert_chain_pem is None:
            problems.append("PROVENANCE_CERT_CHAIN_PEM must be set")
        return problems

    def publishing_deployment_problems(self) -> list[str]:
        return self.publishing.incomplete_clients()

    def search_deployment_problems(self) -> list[str]:
        if "provider" not in self.search.model_fields_set or self.search.provider == "fake":
            return ["SEARCH_PROVIDER must be tavily or exa"]
        if self.search.api_key is None:
            return [f"SEARCH_{self.search.provider.upper()}_API_KEY must be set"]
        return []

    def ai_deployment_problems(self) -> list[str]:
        required = {
            "AI_ANTHROPIC_API_KEY": self.ai.anthropic_api_key,
            "OPENAI_API_KEY": self.openai.api_key,
            "AI_LANGFUSE_PUBLIC_KEY": self.ai.langfuse_public_key,
            "AI_LANGFUSE_SECRET_KEY": self.ai.langfuse_secret_key,
        }
        return [f"{name} must be set" for name, value in required.items() if value is None]

    def service_deployment_problems(self) -> list[str]:
        problems: list[str] = []
        if "allowed_origins" not in self.cors.model_fields_set or not self.cors.allowed_origins:
            problems.append("CORS_ALLOWED_ORIGINS must be set")
        if any(origin.startswith("http://") for origin in self.cors.allowed_origins):
            problems.append("CORS_ALLOWED_ORIGINS must use https")
        if self.security.pagination_secret is None:
            problems.append("SECURITY_PAGINATION_SECRET must be set")
        if self.turnstile.secret_key is None:
            problems.append("TURNSTILE_SECRET_KEY must be set")
        if self.catalog.revalidation_secret is None:
            problems.append("CATALOG_REVALIDATION_SECRET must be set")
        if self.share.internal_secret is None:
            problems.append("SHARE_INTERNAL_SECRET must be set")
        problems.extend(self.auth_deployment_problems())
        problems.extend(self.billing_deployment_problems())
        problems.extend(self.oauth_server_deployment_problems())
        problems.extend(self.mcp_deployment_problems())
        return problems

    def mcp_deployment_problems(self) -> list[str]:
        problems: list[str] = []
        if not self.mcp.request_state_keys:
            problems.append("MCP_REQUEST_STATE_KEYS must be set")
        if any(origin.startswith("http://") for origin in self.mcp.allowed_origins):
            problems.append("MCP_ALLOWED_ORIGINS must use https")
        return problems

    def oauth_server_deployment_problems(self) -> list[str]:
        problems: list[str] = []
        if "resource_url" not in self.mcp.model_fields_set or not self.mcp.resource_url.startswith("https://"):
            problems.append("MCP_RESOURCE_URL must be explicitly set to https")
        consent = self.oauth_server.consent_url
        if consent is not None and not consent.startswith(f"{self.auth.web_origin}/"):
            problems.append("OAUTH_CONSENT_URL must be on AUTH_WEB_ORIGIN")
        return problems

    def audio_deployment_problems(self) -> list[str]:
        problems: list[str] = []
        if "elevenlabs" in self.audio.providers and self.elevenlabs.api_key is None:
            problems.append("ELEVENLABS_API_KEY must be set")
        if "openai" in self.audio.providers and self.openai.api_key is None:
            problems.append("OPENAI_API_KEY must be set")
        return problems

    def media_deployment_problems(self) -> list[str]:
        problems: list[str] = []
        if "delivery_mode" not in self.media.model_fields_set:
            problems.append("MEDIA_DELIVERY_MODE must be set")
        if self.media.delivery_mode is MediaDeliveryMode.CLOUDFRONT:
            required: dict[str, object] = {
                "CDN_DOMAIN": self.media.cdn_domain,
                "CLOUDFRONT_KEY_PAIR_ID": self.media.cloudfront_key_pair_id,
                "MEDIA_COOKIE_DOMAIN or AUTH_COOKIE_DOMAIN": self.media_cookie_domain,
            }
            if self.app.role in SERVICE_CHECKED_ROLES:
                required["CLOUDFRONT_PRIVATE_KEY"] = self.media.cloudfront_private_key
            problems.extend(f"{name} must be set" for name, value in required.items() if not value)
        return problems

    def billing_deployment_problems(self) -> list[str]:
        required = {
            "BILLING_RAZORPAY_KEY_ID": self.billing.razorpay_key_id,
            "BILLING_RAZORPAY_KEY_SECRET": self.billing.razorpay_key_secret,
            "BILLING_RAZORPAY_WEBHOOK_SECRET": self.billing.razorpay_webhook_secret,
        }
        return [f"{name} must be set" for name, value in required.items() if not value]

    def auth_deployment_problems(self) -> list[str]:
        required = {
            "AUTH_JWT_KEYS": self.auth.jwt_keys,
            "AUTH_OTP_PEPPER": self.auth.otp_pepper,
            "AUTH_CSRF_SECRET": self.auth.csrf_secret,
            "AUTH_COOKIE_DOMAIN": self.auth.cookie_domain,
            "AUTH_GOOGLE_CLIENT_ID": self.auth.google_client_id,
            "AUTH_GOOGLE_CLIENT_SECRET": self.auth.google_client_secret,
            "AUTH_GITHUB_CLIENT_ID": self.auth.github_client_id,
            "AUTH_GITHUB_CLIENT_SECRET": self.auth.github_client_secret,
            "AUTH_MICROSOFT_CLIENT_ID": self.auth.microsoft_client_id,
            "AUTH_MICROSOFT_CLIENT_SECRET": self.auth.microsoft_client_secret,
            "NOTIFICATIONS_WHATSAPP_TOKEN": self.notifications.whatsapp_token,
            "NOTIFICATIONS_WHATSAPP_PHONE_NUMBER_ID": self.notifications.whatsapp_phone_number_id,
        }
        problems = [f"{name} must be set" for name, value in required.items() if not value]
        if self.auth.jwt_current_kid not in self.auth.jwt_keys:
            problems.append("AUTH_JWT_CURRENT_KID must select a configured key")
        for name in ("web_origin", "api_origin", "jwt_issuer"):
            value: str = getattr(self.auth, name)
            if name not in self.auth.model_fields_set or not value.startswith("https://"):
                problems.append(f"AUTH_{name.upper()} must be explicitly set to https")
        if self.auth.web_origin not in self.cors.allowed_origins:
            problems.append("AUTH_WEB_ORIGIN must appear in CORS_ALLOWED_ORIGINS")
        if self.notifications.email_backend != "ses" or "sender" not in self.notifications.model_fields_set:
            problems.append("deployed email requires SES and an explicit NOTIFICATIONS_SENDER")
        if self.notifications.ses_notifications_topic_arn is None:
            problems.append("SES_NOTIFICATIONS_TOPIC_ARN must be set")
        return problems

    @property
    def is_local(self) -> bool:
        return self.app.env is AppEnv.LOCAL

    @property
    def is_fake_providers(self) -> bool:
        return self.app.providers_mode is ProvidersMode.FAKE

    @property
    def test_routes_enabled(self) -> bool:
        return self.app.env in TEST_ROUTE_ENVIRONMENTS

    @property
    def oauth_issuer(self) -> str:
        return self.auth.api_origin

    @property
    def oauth_consent_url(self) -> str:
        return self.oauth_server.consent_url or f"{self.auth.web_origin}/oauth/consent"

    @property
    def publishing_redirect_base(self) -> str:
        return self.publishing.oauth_redirect_base or self.auth.api_origin

    @property
    def media_cookie_domain(self) -> str | None:
        return self.media.cookie_domain or self.auth.cookie_domain

    @property
    def parallel_render_pages(self) -> int:
        if self.render.parallel_pages is not None:
            return self.render.parallel_pages
        return max(1, min(MAX_RENDER_PAGES, os.cpu_count() or 1))

    @property
    def pagination_secret(self) -> bytes:
        secret = self.security.pagination_secret
        value = secret.get_secret_value() if secret is not None else DEVELOPMENT_CURSOR_SIGNING_SEED
        return value.encode()

    @property
    def encryption_keys(self) -> dict[int, bytes]:
        if not self.encryption.keys:
            return {1: base64.b64decode(DEVELOPMENT_ENCRYPTION_KEY)}
        return {version: base64.b64decode(key.get_secret_value()) for version, key in self.encryption.keys.items()}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
