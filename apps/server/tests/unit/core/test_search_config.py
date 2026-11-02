from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError
from tests.fakes.settings import STRONG_SECRET
from tests.fakes.settings import deployed_settings as deployed

from motionile.core.config import (
    DEFAULT_BOT_USER_AGENT,
    AppEnv,
    AppRole,
    AppSettings,
    KnowledgeSettings,
    ProvidersMode,
    SearchSettings,
    Settings,
)

SEARCH_VARIABLES = (
    "SEARCH_PROVIDER",
    "SEARCH_TAVILY_API_KEY",
    "SEARCH_EXA_API_KEY",
    "SEARCH_USER_AGENT",
    "KNOWLEDGE_USER_AGENT",
    "KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SEARCH_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_defaults_use_the_fake_provider_and_the_identifying_user_agent() -> None:
    settings = Settings()

    assert settings.search.provider == "fake"
    assert settings.search.api_key is None
    assert settings.search.user_agent == DEFAULT_BOT_USER_AGENT
    assert settings.knowledge.user_agent == DEFAULT_BOT_USER_AGENT
    assert settings.knowledge.allow_private_fetch_for_tests is False
    assert "https://motionile.com/bot" in DEFAULT_BOT_USER_AGENT


def test_search_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEARCH_PROVIDER", "exa")
    monkeypatch.setenv("SEARCH_EXA_API_KEY", "exa-key")
    monkeypatch.setenv("SEARCH_TAVILY_API_KEY", "tavily-key")
    monkeypatch.setenv("SEARCH_USER_AGENT", "ExampleBot/2 (+https://example.com/bot)")
    monkeypatch.setenv("KNOWLEDGE_USER_AGENT", "ExampleFetcher/2 (+https://example.com/fetcher)")

    settings = Settings()

    assert settings.search.provider == "exa"
    assert settings.search.api_key is not None
    assert settings.search.api_key.get_secret_value() == "exa-key"
    assert settings.search.user_agent == "ExampleBot/2 (+https://example.com/bot)"
    assert settings.knowledge.user_agent == "ExampleFetcher/2 (+https://example.com/fetcher)"


def test_blank_values_fall_back_to_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEARCH_PROVIDER", "")
    monkeypatch.setenv("SEARCH_TAVILY_API_KEY", "")
    monkeypatch.setenv("SEARCH_USER_AGENT", "")
    monkeypatch.setenv("KNOWLEDGE_USER_AGENT", "")

    settings = Settings()

    assert settings.search.provider == "fake"
    assert settings.search.tavily_api_key is None
    assert settings.search.user_agent == DEFAULT_BOT_USER_AGENT
    assert settings.knowledge.user_agent == DEFAULT_BOT_USER_AGENT


@pytest.mark.parametrize(
    ("provider", "expected"),
    [("tavily", "tavily-secret"), ("exa", "exa-secret"), ("fake", None)],
)
def test_the_api_key_is_the_one_of_the_selected_provider(provider: str, expected: str | None) -> None:
    settings = SearchSettings.model_validate(
        {
            "provider": provider,
            "tavily_api_key": SecretStr("tavily-secret"),
            "exa_api_key": SecretStr("exa-secret"),
        }
    )

    key = settings.api_key

    assert (key.get_secret_value() if key is not None else None) == expected


def test_an_unknown_provider_is_rejected() -> None:
    with pytest.raises(ValidationError):
        SearchSettings.model_validate({"provider": "bing"})


def test_search_keys_are_not_rendered() -> None:
    settings = SearchSettings(provider="tavily", tavily_api_key=SecretStr("tvly-very-secret"))

    assert "tvly-very-secret" not in repr(settings)
    assert "tvly-very-secret" not in str(settings.model_dump())


@pytest.mark.parametrize(
    "user_agent",
    [
        "",
        "MotionileBot/1.0",
        "MotionileBot/1.0 (+ftp://motionile.com/bot)",
        "MotionileBot/1.0 (+https://motionile.com/bot)\r\nX-Injected: 1",
        "MotionileBot/1.0 (+https://motionile.com/bot) é",
        " MotionileBot/1.0 (+https://motionile.com/bot)",
        "M" * 200 + " (+https://motionile.com/bot)",
    ],
)
def test_the_user_agent_must_name_a_contact_url_in_plain_ascii(user_agent: str) -> None:
    with pytest.raises(ValidationError):
        SearchSettings.model_validate({"user_agent": user_agent})
    with pytest.raises(ValidationError):
        KnowledgeSettings.model_validate({"user_agent": user_agent})


@pytest.mark.parametrize("environment", [AppEnv.LOCAL, AppEnv.CI])
def test_private_fetching_for_tests_is_allowed_locally_and_in_ci(environment: AppEnv) -> None:
    settings = Settings(
        app=AppSettings(env=environment), knowledge=KnowledgeSettings(allow_private_fetch_for_tests=True)
    )

    assert settings.knowledge.allow_private_fetch_for_tests is True


@pytest.mark.parametrize("environment", [AppEnv.STAGING, AppEnv.PRODUCTION])
def test_private_fetching_for_tests_is_rejected_when_deployed(environment: AppEnv) -> None:
    with pytest.raises(ValidationError, match="KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS"):
        Settings(app=AppSettings(env=environment), knowledge=KnowledgeSettings(allow_private_fetch_for_tests=True))


@pytest.mark.parametrize("environment", [AppEnv.LOCAL, AppEnv.CI])
def test_private_fetching_for_tests_is_rejected_with_live_providers(environment: AppEnv) -> None:
    with pytest.raises(ValidationError, match="requires local or CI with fake providers"):
        Settings(
            app=AppSettings(env=environment, providers_mode=ProvidersMode.LIVE),
            knowledge=KnowledgeSettings(allow_private_fetch_for_tests=True),
        )


def test_private_fetching_for_tests_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS", "true")

    assert Settings().knowledge.allow_private_fetch_for_tests is True


def test_the_fake_provider_cannot_be_chosen_explicitly_with_live_providers() -> None:
    with pytest.raises(ValidationError, match="SEARCH_PROVIDER=fake requires PROVIDERS_MODE=fake"):
        Settings(
            app=AppSettings(env=AppEnv.LOCAL, providers_mode=ProvidersMode.LIVE),
            search=SearchSettings(provider="fake"),
        )


def test_the_fake_provider_is_fine_with_fake_providers() -> None:
    settings = Settings(
        app=AppSettings(env=AppEnv.CI, providers_mode=ProvidersMode.FAKE), search=SearchSettings(provider="fake")
    )

    assert settings.search.provider == "fake"


def test_live_providers_outside_deployment_tolerate_the_unset_default() -> None:
    settings = Settings(app=AppSettings(env=AppEnv.LOCAL, providers_mode=ProvidersMode.LIVE))

    assert settings.search.provider == "fake"


@pytest.mark.parametrize("environment", [AppEnv.STAGING, AppEnv.PRODUCTION])
def test_deployed_environments_accept_a_complete_search_configuration(environment: AppEnv) -> None:
    settings = deployed(environment)

    assert settings.search_deployment_problems() == []
    assert settings.deployment_problems() == []


@pytest.mark.parametrize("environment", [AppEnv.STAGING, AppEnv.PRODUCTION])
def test_deployed_environments_reject_an_unset_search_provider(environment: AppEnv) -> None:
    with pytest.raises(ValidationError) as raised:
        Settings(app=AppSettings(env=environment))

    assert "SEARCH_PROVIDER must be tavily or exa" in str(raised.value)


def test_deployed_environments_reject_the_fake_provider() -> None:
    settings = deployed().model_copy(update={"search": SearchSettings(provider="fake")})

    assert settings.search_deployment_problems() == ["SEARCH_PROVIDER must be tavily or exa"]


@pytest.mark.parametrize(
    ("provider", "missing"),
    [("tavily", "SEARCH_TAVILY_API_KEY"), ("exa", "SEARCH_EXA_API_KEY")],
)
def test_each_selected_provider_needs_its_own_key_when_deployed(provider: str, missing: str) -> None:
    other = SecretStr("other-provider-key")
    search = SearchSettings.model_validate(
        {"provider": provider, "tavily_api_key": other if provider == "exa" else None}
    )
    settings = deployed().model_copy(update={"search": search})

    assert settings.search_deployment_problems() == [f"{missing} must be set"]


def test_the_other_providers_key_does_not_satisfy_the_requirement() -> None:
    search = SearchSettings(provider="exa", tavily_api_key=STRONG_SECRET)
    settings = deployed().model_copy(update={"search": search})

    assert settings.search_deployment_problems() == ["SEARCH_EXA_API_KEY must be set"]


def test_a_render_worker_needs_no_search_configuration() -> None:
    settings = deployed().model_copy(
        update={
            "app": AppSettings(env=AppEnv.PRODUCTION, providers_mode=ProvidersMode.LIVE, role=AppRole.RENDER_WORKER)
        }
    )
    settings = settings.model_copy(update={"search": SearchSettings()})

    assert not any("SEARCH_" in problem for problem in settings.deployment_problems())


REPOSITORY = Path(__file__).resolve().parents[5]
ENV_EXAMPLES = (REPOSITORY / ".env.example", REPOSITORY / "apps" / "server" / ".env.example")
DEPLOYED_VARIABLES = (
    "SEARCH_PROVIDER",
    "SEARCH_TAVILY_API_KEY",
    "SEARCH_EXA_API_KEY",
    "SEARCH_USER_AGENT",
    "KNOWLEDGE_USER_AGENT",
)


def example_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(("SEARCH_", "KNOWLEDGE_")):
            name, _, value = line.partition("=")
            values[name] = value
    return values


@pytest.mark.parametrize("path", ENV_EXAMPLES)
def test_the_environment_examples_list_every_setting_with_its_default(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = example_values(path)
    for name, value in values.items():
        monkeypatch.setenv(name, value)

    settings = Settings()

    assert settings.search == SearchSettings.model_validate({})
    assert settings.knowledge == KnowledgeSettings.model_validate({})
    expected = {f"SEARCH_{field.upper()}" for field in SearchSettings.model_fields}
    expected |= {f"KNOWLEDGE_{field.upper()}" for field in KnowledgeSettings.model_fields}
    assert set(values) == expected


def parameter_rows() -> dict[str, list[str]]:
    lines = (REPOSITORY / "deploy" / "parameters.csv").read_text(encoding="utf-8").splitlines()[1:]
    return {line.split(",")[0]: line.split(",") for line in lines}


def test_the_parameter_catalog_lists_the_deployed_search_variables_as_owner_parameters() -> None:
    rows = parameter_rows()

    for name in DEPLOYED_VARIABLES:
        assert len(rows[name]) == 4
        assert rows[name][1] == "owner"
    assert rows["SEARCH_PROVIDER"][2] == "yes"
    assert "KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS" not in rows


def test_the_compose_files_pass_the_search_variables_to_the_application() -> None:
    base = (REPOSITORY / "deploy" / "compose.yml").read_text(encoding="utf-8")
    production = (REPOSITORY / "deploy" / "compose.prod.yml").read_text(encoding="utf-8")

    for name in (*DEPLOYED_VARIABLES, "KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS"):
        assert f"{name}: ${{{name}:-}}" in base
    assert "SEARCH_PROVIDER: ${SEARCH_PROVIDER:?set SEARCH_PROVIDER}" in production
    assert 'KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS: "false"' in production
    assert "KNOWLEDGE_ALLOW_PRIVATE_FETCH_FOR_TESTS: ${" not in production
