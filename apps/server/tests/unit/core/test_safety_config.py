import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr, ValidationError
from tests.fakes.certificates import private_key_pem, root_certificate_pem, self_signed_pair_pem, signing_chain_pem
from tests.fakes.settings import (
    ENCRYPTION_KEY,
    INJECTION_MODEL_FIXTURE,
    KMS_KEY_ARN,
    STRONG_SECRET,
    deployed_provenance,
    deployed_settings,
)

from motionile.core.config import (
    DEFAULT_INJECTION_MODEL_DIR,
    AppEnv,
    AppRole,
    AppSettings,
    DatabaseSettings,
    ElevenLabsSettings,
    EncryptionSettings,
    ImagesSettings,
    MediaDeliveryMode,
    MediaSettings,
    ProvenanceSettings,
    ProvidersMode,
    RedisSettings,
    SafetySettings,
    Settings,
    StockSettings,
    StorageSettings,
    injection_model_problems,
)

MODEL_BYTES = b"exported model bytes"


def write_model(directory: Path, *, model_id: str = "pg2-22m-int8", passed: bool = True, digest: str = "") -> Path:
    model_directory = directory / model_id
    model_directory.mkdir(parents=True)
    (model_directory / "model.onnx").write_bytes(MODEL_BYTES)
    (model_directory / "tokenizer.json").write_text("{}", encoding="utf-8")
    record = {
        "models": [{"id": model_id, "sha256": digest or hashlib.sha256(MODEL_BYTES).hexdigest(), "passed": passed}]
    }
    (directory / "parity.json").write_text(json.dumps(record), encoding="utf-8")
    return model_directory


def render_worker(provenance: ProvenanceSettings, env: AppEnv = AppEnv.PRODUCTION) -> Settings:
    return Settings(
        app=AppSettings(env=AppEnv.LOCAL, providers_mode=ProvidersMode.LIVE, role=AppRole.RENDER_WORKER),
        elevenlabs=ElevenLabsSettings(api_key=STRONG_SECRET),
        media=MediaSettings(delivery_mode=MediaDeliveryMode.PRESIGNED),
        database=DatabaseSettings(url="postgresql://app@db.internal/motionile?sslmode=verify-full"),
        redis=RedisSettings(url="rediss://:secret@redis.internal:6379/0"),
        encryption=EncryptionSettings(keys={1: ENCRYPTION_KEY}),
        storage=StorageSettings(bucket="motionile-production"),
        provenance=provenance,
    ).model_copy(update={"app": AppSettings(env=env, providers_mode=ProvidersMode.LIVE, role=AppRole.RENDER_WORKER)})


def test_the_safety_defaults_are_safe_for_local_development() -> None:
    settings = Settings()

    assert settings.safety.fail_closed is True
    assert settings.safety.moderation_provider == "openai"
    assert settings.safety.moderation_model == "omni-moderation-2024-09-26"
    assert settings.safety.injection_model_dir == DEFAULT_INJECTION_MODEL_DIR
    assert settings.safety.child_safety_provider == "none"
    assert not settings.safety.child_safety_configured
    assert (settings.safety.clamd_port, settings.safety.clamd_timeout_seconds) == (3310, 30.0)
    assert (settings.safety.parser_memory_mib, settings.safety.parser_cpu_seconds) == (1024, 20)
    assert settings.safety.parser_wall_seconds == 30
    assert settings.images.openai_model == "gpt-image-2.5-flare-2026-09-08"
    assert settings.images.second_provider == "none"
    assert settings.images.cost_fallback_micros_usd == 60_000
    assert settings.stock.configured_providers == ()
    assert settings.provenance.enabled is True
    assert settings.provenance.signer == "local"


def test_safety_values_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAFETY_CLAMD_HOST", "ClamAV")
    monkeypatch.setenv("SAFETY_CHILD_SAFETY_PROVIDER", "hive")
    monkeypatch.setenv("SAFETY_HIVE_CSAM_KEY", "hive-project-key")
    monkeypatch.setenv("SAFETY_INJECTION_THREADS", "4")
    monkeypatch.setenv("STOCK_PEXELS_API_KEY", "pexels-key")
    monkeypatch.setenv("IMAGES_SECOND_PROVIDER", "bfl")

    settings = Settings()

    assert settings.safety.clamd_host == "clamav"
    assert settings.safety.child_safety_configured
    assert settings.safety.injection_threads == 4
    assert settings.stock.configured_providers == ("pexels",)
    assert settings.images.second_provider == "bfl"


@pytest.mark.parametrize(
    "values",
    [
        {"clamd_host": "clamav:3310"},
        {"clamd_host": "tcp://clamav"},
        {"injection_threads": 0},
        {"parser_cpu_seconds": 40, "parser_wall_seconds": 30},
        {"hive_callback_secret": SecretStr("short")},
        {"moderation_model": "Omni Moderation"},
        {"child_safety_provider": "cloudflare"},
    ],
)
def test_invalid_safety_values_are_rejected(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SafetySettings.model_validate(values)


@pytest.mark.parametrize("field", ["moderation_provider", "child_safety_provider"])
def test_fake_safety_providers_require_fake_provider_mode(field: str) -> None:
    with pytest.raises(ValidationError, match="requires PROVIDERS_MODE=fake"):
        Settings(
            app=AppSettings(providers_mode=ProvidersMode.LIVE),
            safety=SafetySettings.model_validate({field: "fake"}),
        )


def test_fake_safety_providers_are_accepted_in_fake_mode() -> None:
    settings = Settings(safety=SafetySettings(moderation_provider="fake", child_safety_provider="fake"))

    assert settings.safety.child_safety_configured


@pytest.mark.parametrize("env", [AppEnv.STAGING, AppEnv.PRODUCTION])
def test_a_complete_deployed_service_has_no_safety_problems(env: AppEnv) -> None:
    settings = deployed_settings(env)

    assert settings.safety_deployment_problems() == []
    assert settings.images_deployment_problems() == []
    assert settings.deployment_problems() == []


def test_a_deployed_service_requires_the_scanner_the_live_moderator_and_the_classifier(tmp_path: Path) -> None:
    settings = deployed_settings().model_copy(
        update={"safety": SafetySettings(injection_model_dir=tmp_path, fail_closed=False)}
    )

    assert settings.safety_deployment_problems() == [
        "SAFETY_FAIL_CLOSED must be true in production",
        "SAFETY_CLAMD_HOST must be set",
        "SAFETY_INJECTION_MODEL_DIR must contain parity.json",
    ]


def test_staging_may_relax_the_global_fail_closed_switch() -> None:
    settings = deployed_settings(AppEnv.STAGING)
    relaxed = settings.model_copy(update={"safety": settings.safety.model_copy(update={"fail_closed": False})})

    assert relaxed.safety_deployment_problems() == []


def test_a_deployed_service_must_use_the_live_moderator() -> None:
    settings = deployed_settings()
    faked = settings.model_copy(update={"safety": settings.safety.model_copy(update={"moderation_provider": "fake"})})

    assert faked.safety_deployment_problems() == ["SAFETY_MODERATION_PROVIDER must be openai"]


def test_the_hive_provider_needs_its_project_key_and_callback_secret() -> None:
    settings = deployed_settings()
    hive = settings.safety.model_copy(update={"child_safety_provider": "hive", "hive_csam_key": STRONG_SECRET})
    complete = hive.model_copy(update={"hive_callback_secret": STRONG_SECRET})

    assert settings.model_copy(update={"safety": hive}).safety_deployment_problems() == [
        "SAFETY_HIVE_CSAM_KEY and SAFETY_HIVE_CALLBACK_SECRET must be set for the hive provider"
    ]
    assert settings.model_copy(update={"safety": complete}).safety_deployment_problems() == []


def test_a_missing_child_safety_provider_is_not_a_startup_problem() -> None:
    settings = deployed_settings()

    assert settings.safety.child_safety_provider == "none"
    assert settings.deployment_problems() == []


def test_the_shipped_fixture_matches_its_parity_record() -> None:
    assert injection_model_problems(INJECTION_MODEL_FIXTURE) == []


def test_a_model_that_passed_its_parity_gate_is_accepted(tmp_path: Path) -> None:
    write_model(tmp_path)

    assert injection_model_problems(tmp_path) == []


def test_a_model_whose_bytes_changed_is_refused(tmp_path: Path) -> None:
    write_model(tmp_path, digest="0" * 64)

    assert injection_model_problems(tmp_path) == [
        "prompt-injection model pg2-22m-int8 does not match the SHA-256 in its parity record"
    ]


def test_a_model_without_its_tokenizer_is_refused(tmp_path: Path) -> None:
    (write_model(tmp_path) / "tokenizer.json").unlink()

    assert injection_model_problems(tmp_path) == [
        "prompt-injection model pg2-22m-int8 is missing its model or tokenizer file"
    ]


def test_a_directory_where_no_model_passed_parity_is_refused(tmp_path: Path) -> None:
    write_model(tmp_path, passed=False)

    assert injection_model_problems(tmp_path) == [
        "no prompt-injection model in SAFETY_INJECTION_MODEL_DIR passed its parity gate"
    ]


@pytest.mark.parametrize("content", ["not json", '{"models": []}', '{"models": [{"id": "Bad Id", "passed": true}]}'])
def test_an_invalid_parity_record_is_refused(tmp_path: Path, content: str) -> None:
    (tmp_path / "parity.json").write_text(content, encoding="utf-8")

    assert injection_model_problems(tmp_path) == ["SAFETY_INJECTION_MODEL_DIR/parity.json is not a valid parity record"]


@pytest.mark.parametrize(
    ("provider", "key_field", "problem"),
    [
        ("bfl", "bfl_api_key", "IMAGES_BFL_API_KEY must be set for IMAGES_SECOND_PROVIDER=bfl"),
        ("gemini", "gemini_api_key", "IMAGES_GEMINI_API_KEY must be set for IMAGES_SECOND_PROVIDER=gemini"),
    ],
)
def test_a_second_image_provider_needs_its_key(provider: str, key_field: str, problem: str) -> None:
    settings = deployed_settings()
    missing = settings.model_copy(update={"images": ImagesSettings.model_validate({"second_provider": provider})})
    present = settings.model_copy(
        update={"images": ImagesSettings.model_validate({"second_provider": provider, key_field: STRONG_SECRET})}
    )

    assert missing.images_deployment_problems() == [problem]
    assert present.images_deployment_problems() == []


def test_stock_keys_are_optional_and_never_rendered() -> None:
    settings = Settings(stock=StockSettings(pixabay_api_key=SecretStr("pixabay-secret")))

    assert settings.stock.configured_providers == ("pixabay",)
    assert "pixabay-secret" not in repr(settings)


def test_a_render_worker_signs_with_kms_in_deployed_environments() -> None:
    assert render_worker(deployed_provenance()).provenance_deployment_problems() == []
    assert render_worker(ProvenanceSettings()).provenance_deployment_problems() == [
        "PROVENANCE_SIGNER must be kms",
        "PROVENANCE_KMS_KEY_ARN must be set",
        "PROVENANCE_CERT_CHAIN_PEM must be set",
    ]


def test_content_credentials_cannot_be_switched_off_in_production() -> None:
    disabled = ProvenanceSettings(enabled=False)

    assert render_worker(disabled).provenance_deployment_problems() == ["PROVENANCE_ENABLED must be true in production"]
    assert render_worker(disabled, AppEnv.STAGING).provenance_deployment_problems() == []


def test_only_the_render_worker_needs_the_signer() -> None:
    assert "PROVENANCE_KMS_KEY_ARN must be set" not in deployed_settings().deployment_problems()


def test_the_certificate_chain_and_trust_anchors_are_parsed() -> None:
    provenance = ProvenanceSettings(cert_chain_pem=signing_chain_pem(), trust_anchors_pem=root_certificate_pem())

    assert provenance.certificate_chain is not None
    assert provenance.certificate_chain.count(b"BEGIN CERTIFICATE") == 2
    assert provenance.trust_anchors is not None


def test_a_chain_given_with_escaped_newlines_is_accepted() -> None:
    escaped = signing_chain_pem().replace("\n", "\\n")

    provenance = ProvenanceSettings(cert_chain_pem=escaped)

    assert provenance.certificate_chain == signing_chain_pem().strip().encode()


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"cert_chain_pem": "not a certificate"}, "must be PEM certificates"),
        ({"cert_chain_pem": root_certificate_pem()}, "issuing certificates"),
        ({"cert_chain_pem": self_signed_pair_pem()}, "must not be self-signed"),
        ({"trust_anchors_pem": "-----BEGIN CERTIFICATE-----\ngarbage\n-----END CERTIFICATE-----"}, "PEM"),
        ({"kms_key_arn": "arn:aws:s3:::bucket"}, "KMS key or alias ARN"),
        ({"kms_key_arn": "arn:aws:kms:ap-south-1:123:key/abc"}, "KMS key or alias ARN"),
        ({"local_private_key_pem": SecretStr(private_key_pem(ec.SECP384R1()))}, "P-256"),
        ({"local_private_key_pem": SecretStr("plain text")}, "P-256"),
        ({"tsa_url": "ftp://tsa.example.com"}, "http or https"),
        ({"tsa_url": "https://user:pass@tsa.example.com"}, "http or https"),
        ({"signer": "hsm"}, "signer"),
    ],
)
def test_invalid_provenance_values_are_rejected(values: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ProvenanceSettings.model_validate(values)


@pytest.mark.parametrize(
    "arn",
    [
        KMS_KEY_ARN,
        "arn:aws:kms:us-east-1:123456789012:key/mrk-0123456789abcdef0123456789abcdef",
        "arn:aws:kms:ap-south-1:123456789012:alias/motionile-production-c2pa",
    ],
)
def test_kms_key_and_alias_arns_are_accepted(arn: str) -> None:
    assert ProvenanceSettings(kms_key_arn=arn).kms_key_arn == arn


def test_a_p256_development_key_is_accepted_and_never_rendered() -> None:
    key = private_key_pem(ec.SECP256R1())

    provenance = ProvenanceSettings(local_private_key_pem=SecretStr(key))

    assert "PRIVATE KEY" not in repr(provenance)


REPOSITORY = Path(__file__).resolve().parents[5]
ENV_EXAMPLES = (REPOSITORY / ".env.example", REPOSITORY / "apps" / "server" / ".env.example")
PHASE_13_PREFIXES = ("SAFETY_", "IMAGES_", "STOCK_", "PROVENANCE_")


def example_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(PHASE_13_PREFIXES):
            name, _, value = line.partition("=")
            values[name] = value
    return values


def documented_names() -> set[str]:
    groups = (
        ("SAFETY_", set(SafetySettings.model_fields)),
        ("IMAGES_", set(ImagesSettings.model_fields)),
        ("STOCK_", set(StockSettings.model_fields)),
        ("PROVENANCE_", set(ProvenanceSettings.model_fields)),
    )
    return {f"{prefix}{field.upper()}" for prefix, fields in groups for field in fields}


@pytest.mark.parametrize("path", ENV_EXAMPLES)
def test_the_environment_examples_list_every_phase_13_setting_with_its_default(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = example_values(path)
    for name, value in values.items():
        monkeypatch.setenv(name, value)

    settings = Settings()

    assert set(values) == documented_names()
    assert settings.safety == SafetySettings.model_construct()
    assert settings.images == ImagesSettings.model_construct()
    assert settings.stock == StockSettings.model_construct()
    assert settings.provenance == ProvenanceSettings.model_construct()
