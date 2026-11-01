import pytest

from motionile.modules.platform import SETTINGS
from motionile.modules.platform.registry import validate_setting

EXPECTED_DEFAULTS: dict[str, int | bool | list[str]] = {
    "memory.max_per_user": 500,
    "memory.max_length": 500,
    "memory.recall_token_budget": 600,
    "memory.recall_limit": 8,
    "memory.dedup_similarity_milli": 920,
    "memory.proposals_per_job": 3,
    "knowledge.max_sources_per_user": 50,
    "knowledge.max_chunks_per_user": 20000,
    "knowledge.max_upload_bytes": 20971520,
    "knowledge.max_pages": 200,
    "knowledge.max_characters": 400000,
    "knowledge.url_timeout_seconds": 15,
    "knowledge.url_max_bytes": 5242880,
    "knowledge.domain_rate_limit_per_minute": 6,
    "rag.token_budget": 3000,
    "rag.top_k": 8,
    "rag.rerank_enabled": False,
    "search.web_retention_days": 30,
    "search.max_results": 5,
    "search.domain_blocklist": [],
    "search.domain_allowlist": [],
    "skills.max_per_user": 30,
    "skills.max_versions_per_skill": 50,
    "skills.max_bytes_per_user": 52428800,
    "skills.preview_credits": 15,
    "charging.web_search_credits": 5,
}
PUBLIC_KEYS = {
    "charging.web_search_credits",
    "skills.preview_credits",
    "skills.max_per_user",
    "memory.max_per_user",
    "memory.max_length",
    "knowledge.max_sources_per_user",
    "knowledge.max_upload_bytes",
}
INTEGER_KEYS = sorted(
    key for key, value in EXPECTED_DEFAULTS.items() if isinstance(value, int) and not isinstance(value, bool)
)
DOMAIN_KEYS = ("search.domain_blocklist", "search.domain_allowlist")


def test_every_phase_ten_key_is_registered_with_its_default() -> None:
    assert set(EXPECTED_DEFAULTS) <= set(SETTINGS)
    for key, default in EXPECTED_DEFAULTS.items():
        assert SETTINGS[key].default == default
        assert validate_setting(key, default) == default
        assert SETTINGS[key].description


def test_only_the_user_facing_limits_and_prices_are_public() -> None:
    public = {key for key in EXPECTED_DEFAULTS if SETTINGS[key].public}

    assert public == PUBLIC_KEYS


@pytest.mark.parametrize("key", INTEGER_KEYS)
def test_integer_settings_are_bounded_on_both_sides(key: str) -> None:
    schema = SETTINGS[key].schema
    minimum = schema["minimum"]
    maximum = schema["maximum"]
    assert isinstance(minimum, int)
    assert isinstance(maximum, int)

    assert validate_setting(key, minimum) == minimum
    assert validate_setting(key, maximum) == maximum
    with pytest.raises(ValueError, match="outside its allowed range"):
        validate_setting(key, minimum - 1)
    with pytest.raises(ValueError, match="outside its allowed range"):
        validate_setting(key, maximum + 1)


@pytest.mark.parametrize("key", INTEGER_KEYS)
def test_integer_settings_reject_booleans_and_text(key: str) -> None:
    with pytest.raises(ValueError, match="must be an integer"):
        validate_setting(key, True)
    with pytest.raises(ValueError, match="must be an integer"):
        validate_setting(key, "5")


def test_the_memory_length_limit_never_exceeds_the_column_check() -> None:
    assert SETTINGS["memory.max_length"].schema["maximum"] == 500


def test_the_dedup_similarity_is_a_fraction_in_thousandths() -> None:
    assert SETTINGS["memory.dedup_similarity_milli"].schema["maximum"] == 1000


def test_the_reranker_flag_is_a_private_boolean() -> None:
    definition = SETTINGS["rag.rerank_enabled"]

    assert definition.schema == {"type": "boolean"}
    assert validate_setting("rag.rerank_enabled", True) is True
    with pytest.raises(ValueError, match="wrong type"):
        validate_setting("rag.rerank_enabled", 1)


@pytest.mark.parametrize("key", DOMAIN_KEYS)
def test_domain_lists_accept_lowercase_host_names(key: str) -> None:
    value = ["example.com", "docs.example.co.uk", "xn--bcher-kva.example", "a-b.c1.io"]

    assert validate_setting(key, value) == value
    assert validate_setting(key, []) == []


@pytest.mark.parametrize("key", DOMAIN_KEYS)
@pytest.mark.parametrize(
    "domain",
    [
        "Example.com",
        "localhost",
        "-bad.example.com",
        "bad-.example.com",
        "a..b.com",
        "http://example.com",
        "exa mple.com",
        "",
    ],
)
def test_domain_lists_reject_malformed_entries(key: str, domain: str) -> None:
    with pytest.raises(ValueError, match="invalid item"):
        validate_setting(key, [domain])


@pytest.mark.parametrize("key", DOMAIN_KEYS)
def test_domain_lists_reject_duplicates_and_oversized_lists(key: str) -> None:
    with pytest.raises(ValueError, match="unique"):
        validate_setting(key, ["example.com", "example.com"])
    with pytest.raises(ValueError, match="too many"):
        validate_setting(key, [f"site{index}.example.com" for index in range(501)])
