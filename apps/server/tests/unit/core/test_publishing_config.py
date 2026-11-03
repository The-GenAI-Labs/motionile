from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError
from tests.fakes.settings import STRONG_SECRET, deployed_settings

from motionile.core.config import (
    AppEnv,
    AppSettings,
    AuthSettings,
    ProvidersMode,
    PublishingSettings,
    Settings,
)


def test_publishing_is_unconfigured_by_default() -> None:
    settings = PublishingSettings()

    assert settings.credentials_for("youtube") is None
    assert settings.incomplete_clients() == []
    assert settings.graph_api_version == "v26.0"
    assert settings.youtube_api_audited is False
    assert settings.tiktok_api_audited is False
    assert settings.pull_url_ttl_seconds == 3_600
    assert settings.test_origins == ()


def test_google_credentials_serve_both_youtube_and_blogger() -> None:
    settings = PublishingSettings(google_client_id="google-id", google_client_secret=SecretStr("google-secret"))

    for platform in ("youtube", "blogger"):
        credentials = settings.credentials_for(platform)
        assert credentials is not None
        assert credentials.client_id == "google-id"
        assert credentials.client_secret.get_secret_value() == "google-secret"
    assert settings.credentials_for("linkedin") is None


def test_every_oauth_platform_resolves_its_own_client() -> None:
    settings = PublishingSettings(
        linkedin_client_id="li",
        linkedin_client_secret=SecretStr("li-secret"),
        linkedin_pages_client_id="li-pages",
        linkedin_pages_client_secret=SecretStr("li-pages-secret"),
        facebook_app_id="fb",
        facebook_app_secret=SecretStr("fb-secret"),
        threads_app_id="th",
        threads_app_secret=SecretStr("th-secret"),
        x_client_id="x",
        x_client_secret=SecretStr("x-secret"),
        tiktok_client_key="tt",
        tiktok_client_secret=SecretStr("tt-secret"),
    )

    resolved = {
        platform: settings.credentials_for(platform)
        for platform in ("linkedin", "linkedin_pages", "facebook", "instagram", "threads", "x", "tiktok")
    }

    assert {platform: item.client_id for platform, item in resolved.items() if item} == {
        "linkedin": "li",
        "linkedin_pages": "li-pages",
        "facebook": "fb",
        "instagram": "fb",
        "threads": "th",
        "x": "x",
        "tiktok": "tt",
    }
    assert settings.credentials_for("devto") is None
    assert settings.credentials_for("unknown") is None


def test_a_half_configured_client_is_a_deployment_problem() -> None:
    settings = PublishingSettings(tiktok_client_key="tt", x_client_secret=SecretStr("x-secret"))

    assert settings.incomplete_clients() == [
        "PUBLISHING_X_CLIENT_ID and PUBLISHING_X_CLIENT_SECRET must be set together",
        "PUBLISHING_TIKTOK_CLIENT_KEY and PUBLISHING_TIKTOK_CLIENT_SECRET must be set together",
    ]
    assert settings.credentials_for("x") is None


def test_deployed_settings_refuse_a_half_configured_client_but_accept_none_or_both() -> None:
    assert deployed_settings().deployment_problems() == []
    half = deployed_settings().model_copy(update={"publishing": PublishingSettings(google_client_id="google-id")})
    full = deployed_settings().model_copy(
        update={
            "publishing": PublishingSettings(google_client_id="google-id", google_client_secret=STRONG_SECRET),
        }
    )

    assert half.deployment_problems() == [
        "PUBLISHING_GOOGLE_CLIENT_ID and PUBLISHING_GOOGLE_CLIENT_SECRET must be set together"
    ]
    assert full.deployment_problems() == []


def test_the_redirect_base_defaults_to_the_api_origin_and_can_be_overridden() -> None:
    default = Settings(auth=AuthSettings(api_origin="https://api.motionile.com"))
    custom = Settings(publishing=PublishingSettings(oauth_redirect_base="https://publish.motionile.com/"))

    assert default.publishing_redirect_base == "https://api.motionile.com"
    assert custom.publishing_redirect_base == "https://publish.motionile.com"


@pytest.mark.parametrize(
    "value", ["http://publish.motionile.com", "https://publish.motionile.com/path", "motionile.com"]
)
def test_the_redirect_base_must_be_an_https_origin(value: str) -> None:
    with pytest.raises(ValidationError):
        PublishingSettings(oauth_redirect_base=value)


@pytest.mark.parametrize("version", ["23", "v23", "latest", "v100.0.1"])
def test_the_graph_api_version_must_look_like_a_version(version: str) -> None:
    with pytest.raises(ValidationError):
        PublishingSettings(graph_api_version=version)


@pytest.mark.parametrize("ttl", [299, 21_601])
def test_the_pull_url_lifetime_is_bounded(ttl: int) -> None:
    with pytest.raises(ValidationError):
        PublishingSettings(pull_url_ttl_seconds=ttl)


def test_test_origins_are_accepted_only_in_local_or_ci_with_fake_providers() -> None:
    accepted = Settings(
        app=AppSettings(env=AppEnv.CI, providers_mode=ProvidersMode.FAKE),
        publishing=PublishingSettings(test_origins=("http://fake-platform:9000",)),
    )

    assert accepted.publishing.test_origins == ("http://fake-platform:9000",)
    for env, mode in ((AppEnv.LOCAL, ProvidersMode.LIVE), (AppEnv.STAGING, ProvidersMode.LIVE)):
        with pytest.raises(ValueError, match="PUBLISHING_TEST_ORIGINS"):
            Settings(
                app=AppSettings(env=env, providers_mode=mode),
                publishing=PublishingSettings(test_origins=("http://fake-platform:9000",)),
            )


def test_fake_providers_are_accepted_only_in_local_or_ci_with_fake_providers() -> None:
    accepted = Settings(
        app=AppSettings(env=AppEnv.LOCAL, providers_mode=ProvidersMode.FAKE),
        publishing=PublishingSettings(fake_providers=True),
    )

    assert accepted.publishing.fake_providers is True
    assert PublishingSettings().fake_providers is False
    for env, mode in (
        (AppEnv.CI, ProvidersMode.LIVE),
        (AppEnv.LOCAL, ProvidersMode.LIVE),
        (AppEnv.STAGING, ProvidersMode.LIVE),
    ):
        with pytest.raises(ValueError, match="PUBLISHING_FAKE_PROVIDERS"):
            Settings(
                app=AppSettings(env=env, providers_mode=mode),
                publishing=PublishingSettings(fake_providers=True),
            )


def test_the_environment_is_read_with_the_publishing_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLISHING_TEST_ORIGINS", "http://a:1, http://b:2")
    monkeypatch.setenv("PUBLISHING_TIKTOK_CLIENT_KEY", "key")
    monkeypatch.setenv("PUBLISHING_TIKTOK_CLIENT_SECRET", "secret")
    monkeypatch.setenv("PUBLISHING_YOUTUBE_API_AUDITED", "true")
    monkeypatch.setenv("PUBLISHING_GOOGLE_CLIENT_ID", " ")

    settings = PublishingSettings()

    assert settings.test_origins == ("http://a:1", "http://b:2")
    assert settings.credentials_for("tiktok") is not None
    assert settings.youtube_api_audited is True
    assert settings.google_client_id is None


def test_secrets_are_not_echoed_in_validation_errors() -> None:
    with pytest.raises(ValidationError) as raised:
        PublishingSettings(graph_api_version="bad", x_client_secret=SecretStr("never-print-this-secret"))

    assert "never-print-this-secret" not in str(raised.value)
    assert "never-print-this-secret" not in repr(
        PublishingSettings(x_client_secret=SecretStr("never-print-this-secret"))
    )


REPOSITORY = Path(__file__).resolve().parents[5]
ENV_EXAMPLES = (REPOSITORY / ".env.example", REPOSITORY / "apps" / "server" / ".env.example")
PUBLISHING_VARIABLES = {f"PUBLISHING_{field.upper()}" for field in PublishingSettings.model_fields}


def example_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("PUBLISHING_"):
            name, _, value = line.partition("=")
            values[name] = value
    return values


@pytest.mark.parametrize("path", ENV_EXAMPLES)
def test_the_environment_examples_list_every_publishing_setting_with_its_default(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = example_values(path)
    for name, value in values.items():
        monkeypatch.setenv(name, value)

    from_example = PublishingSettings()
    for name in values:
        monkeypatch.delenv(name)

    assert set(values) == PUBLISHING_VARIABLES
    assert from_example == PublishingSettings()


def parameter_rows() -> dict[str, list[str]]:
    lines = (REPOSITORY / "deploy" / "parameters.csv").read_text(encoding="utf-8").splitlines()[1:]
    return {line.split(",")[0]: line.split(",") for line in lines}


def test_the_parameter_catalog_lists_every_deployed_publishing_variable_as_an_optional_owner_parameter() -> None:
    rows = parameter_rows()

    for name in PUBLISHING_VARIABLES - {"PUBLISHING_TEST_ORIGINS", "PUBLISHING_FAKE_PROVIDERS"}:
        assert len(rows[name]) == 4, name
        assert rows[name][1:3] == ["owner", "no"], name
    assert "PUBLISHING_TEST_ORIGINS" not in rows
    assert "PUBLISHING_FAKE_PROVIDERS" not in rows


def test_the_compose_files_pass_the_publishing_variables_to_the_application() -> None:
    base = (REPOSITORY / "deploy" / "compose.yml").read_text(encoding="utf-8")
    production = (REPOSITORY / "deploy" / "compose.prod.yml").read_text(encoding="utf-8")

    for name in PUBLISHING_VARIABLES:
        assert f"{name}: ${{{name}:-}}" in base
    assert 'PUBLISHING_TEST_ORIGINS: ""' in production
    assert 'PUBLISHING_FAKE_PROVIDERS: "false"' in production
    assert "*publishing-environment" in base
