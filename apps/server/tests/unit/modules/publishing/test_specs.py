from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from tests.fakes.publishing import USER, PublishingWorld, make_spec

from motionile.modules.publishing import (
    Platform,
    PlatformSpecNotFoundError,
    PlatformSpecSeed,
    SpecSeeder,
    SpecSeedError,
    SpecsService,
    load_spec_directory,
)
from motionile.modules.publishing.exceptions import PlatformSpecInvalidError, PlatformSpecVersionConflictError
from motionile.modules.publishing.schemas import PlatformSpecUpdateRequest
from motionile.modules.publishing.spec_model import SpecMetadata

SEED_DIRECTORY = Path(__file__).resolve().parents[4] / "seeds" / "platform_specs"


def seed_document(platform: str = "devto", **overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "revision": 1,
        "platform": platform,
        "display_name": "Example",
        "kind": Platform(platform).kind.value,
        "content_kind": Platform(platform).content_kind.value,
        "aspects": ["16:9", "9:16"],
        "min_duration_ms": 3_000,
        "max_duration_ms": 120_000,
        "max_size_bytes": 500_000_000,
        "caption_max_chars": 2_200,
        "title_max_chars": 100,
        "hashtag_max": 30,
        "counting_method": "characters",
        "rate_limit_per_hour": 20,
        "rate_limit_per_day": 100,
        "account_limit_per_day": 25,
        "required_settings": ["privacy", "made_for_kids"],
        "api_version": "v1",
        "metadata": {
            "source_urls": ["https://example.com/docs/limits"],
            "verified_on": "2026-11-02",
            "notes": ["Checked against the documentation."],
        },
    }
    document.update(overrides)
    return document


def write_seed(directory: Path, platform: str = "devto", **overrides: Any) -> Path:
    path = directory / f"{platform}.yaml"
    path.write_text(yaml.safe_dump(seed_document(platform, **overrides), sort_keys=False), encoding="utf-8")
    return path


def test_a_complete_seed_validates_and_maps_to_columns() -> None:
    seed = PlatformSpecSeed.model_validate(seed_document())

    values = seed.insert_values()

    assert values["platform"] == "devto"
    assert values["kind"] == "api_key"
    assert values["is_enabled"] is False
    assert values["aspects"] == ["16:9", "9:16"]
    assert values["required_settings"] == ["privacy", "made_for_kids"]
    assert values["seed_revision"] == 1
    assert values["metadata_"] == {
        "sourceUrls": ["https://example.com/docs/limits"],
        "verifiedOn": "2026-11-02",
        "notes": ["Checked against the documentation."],
    }
    assert seed.metadata.verified_on == date(2026, 11, 2)


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"extra_field": 1}, "extra_field"),
        ({"aspects": []}, "aspects"),
        ({"aspects": ["4:3"]}, "aspects"),
        ({"aspects": ["16:9", "16:9"]}, "unique"),
        ({"max_duration_ms": 0}, "max_duration_ms"),
        ({"min_duration_ms": 200_000}, "must not exceed"),
        ({"caption_max_chars": -1}, "caption_max_chars"),
        ({"hashtag_max": -1}, "hashtag_max"),
        ({"rate_limit_per_hour": 0}, "rate_limit_per_hour"),
        ({"counting_method": "words"}, "counting_method"),
        ({"required_settings": ["Privacy"]}, "required_settings"),
        ({"required_settings": ["a", "a"]}, "unique"),
        ({"kind": "oauth"}, "connects with api_key"),
        ({"content_kind": "video"}, "publishes article"),
        ({"revision": 0}, "revision"),
        ({"metadata": {"source_urls": [], "verified_on": "2026-11-02"}}, "source_urls"),
        ({"metadata": {"source_urls": ["http://example.com/insecure"], "verified_on": "2026-11-02"}}, "https"),
        ({"metadata": {"source_urls": ["https://example.com/docs"]}}, "verifiedOn"),
    ],
)
def test_invalid_seeds_are_rejected(override: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        PlatformSpecSeed.model_validate(seed_document(**override))


def test_an_unknown_platform_is_rejected() -> None:
    with pytest.raises(ValidationError, match="platform"):
        PlatformSpecSeed.model_validate({**seed_document(), "platform": "myspace"})


def test_the_loader_reads_one_file_per_platform(tmp_path: Path) -> None:
    write_seed(tmp_path, "devto")
    write_seed(tmp_path, "ghost", display_name="Ghost")

    seeds = load_spec_directory(tmp_path)

    assert [seed.platform for seed in seeds] == [Platform.DEVTO, Platform.GHOST]


def test_a_missing_or_empty_directory_loads_nothing(tmp_path: Path) -> None:
    assert load_spec_directory(tmp_path / "absent") == []
    assert load_spec_directory(tmp_path) == []


def test_the_loader_reports_every_problem_with_its_file(tmp_path: Path) -> None:
    write_seed(tmp_path, "devto", max_size_bytes=0)
    (tmp_path / "ghost.yaml").write_text("- not\n- a mapping\n", encoding="utf-8")
    (tmp_path / "hashnode.yaml").write_text("key: [unclosed", encoding="utf-8")
    path = write_seed(tmp_path, "wordpress")
    path.rename(tmp_path / "other.yaml")

    with pytest.raises(SpecSeedError) as raised:
        load_spec_directory(tmp_path)

    text = "\n".join(raised.value.problems)
    assert "devto.yaml: max_size_bytes" in text
    assert "ghost.yaml: the document must be a mapping" in text
    assert "hashnode.yaml: not valid YAML" in text
    assert "other.yaml: the file name must be wordpress.yaml" in text


def test_every_committed_seed_file_is_valid_and_named_after_its_platform() -> None:
    seeds = load_spec_directory(SEED_DIRECTORY)

    assert len({seed.platform for seed in seeds}) == len(seeds)
    for seed in seeds:
        assert seed.metadata.source_urls
        assert seed.kind is seed.platform.kind


async def test_the_seeder_inserts_missing_specs_and_creates_disabled_flags() -> None:
    world = PublishingWorld()
    seeds = [
        PlatformSpecSeed.model_validate(seed_document("devto")),
        PlatformSpecSeed.model_validate(seed_document("x")),
    ]

    report = await SpecSeeder(world.transaction, world.store).sync(seeds)

    assert (report.created, report.updated, report.unchanged, report.skipped_edited, report.flags_created) == (
        2,
        0,
        0,
        0,
        2,
    )
    assert set(world.specs) == {"devto", "x"}
    assert world.specs["devto"].is_enabled is False
    assert world.flags == {"publishing.devto", "publishing.x"}


async def test_the_seeder_is_idempotent_and_keeps_existing_flags() -> None:
    world = PublishingWorld()
    seeder = SpecSeeder(world.transaction, world.store)
    seeds = [PlatformSpecSeed.model_validate(seed_document("devto"))]
    await seeder.sync(seeds)

    again = await seeder.sync(seeds)

    assert (again.created, again.updated, again.unchanged, again.flags_created) == (0, 0, 1, 0)


async def test_a_newer_revision_updates_an_untouched_spec_but_never_overwrites_an_admin_edit() -> None:
    world = PublishingWorld()
    seeder = SpecSeeder(world.transaction, world.store)
    await seeder.sync([PlatformSpecSeed.model_validate(seed_document("devto"))])
    await seeder.sync([PlatformSpecSeed.model_validate(seed_document("x"))])
    world.specs["devto"].is_enabled = True
    world.specs["x"].version = 2
    world.specs["x"].caption_max_chars = 1234
    newer = [
        PlatformSpecSeed.model_validate(seed_document("devto", revision=2, caption_max_chars=5_000)),
        PlatformSpecSeed.model_validate(seed_document("x", revision=2, caption_max_chars=5_000)),
    ]

    report = await seeder.sync(newer)

    assert (report.updated, report.skipped_edited) == (1, 1)
    assert world.specs["devto"].caption_max_chars == 5_000
    assert world.specs["devto"].seed_revision == 2
    assert world.specs["devto"].is_enabled is True
    assert world.specs["x"].caption_max_chars == 1234
    assert world.specs["x"].seed_revision == 1


def make_service(world: PublishingWorld) -> SpecsService:
    return SpecsService(world.transaction, world.store, audit=world.record_audit)


def update_request(**changes: Any) -> PlatformSpecUpdateRequest:
    return PlatformSpecUpdateRequest.model_validate({"version": 1, **changes})


async def test_the_admin_can_list_and_edit_a_spec_with_an_audit_entry() -> None:
    world = PublishingWorld()
    world.specs["x"] = make_spec(Platform.X, caption_max_chars=280, counting_method="x_weighted")
    service = make_service(world)

    listed = await service.list_specs()
    updated = await service.update_spec(
        Platform.X,
        update_request(caption_max_chars=300, is_enabled=False, hashtagMax=None, requiredSettings=["privacy"]),
        USER,
    )

    assert [item.platform for item in listed.items] == [Platform.X]
    assert updated.caption_max_chars == 300
    assert updated.version == 2
    assert updated.required_settings == ["privacy"]
    assert updated.is_enabled is False
    (audit,) = world.audits
    assert audit.action == "publishing.spec_updated"
    assert audit.actor_user_id == USER
    assert audit.metadata["version"] == 2
    assert set(audit.metadata["changes"]) == {"caption_max_chars", "is_enabled", "hashtag_max", "required_settings"}


CLEARABLE = {
    "title_max_chars": "titleMaxChars",
    "hashtag_max": "hashtagMax",
    "rate_limit_per_day": "rateLimitPerDay",
    "account_limit_per_day": "accountLimitPerDay",
    "api_version": "apiVersion",
}


@pytest.mark.parametrize(("column", "alias"), list(CLEARABLE.items()))
async def test_an_explicit_null_clears_an_optional_limit_and_leaves_the_others_alone(column: str, alias: str) -> None:
    world = PublishingWorld()
    optional: dict[str, Any] = {
        "title_max_chars": 100,
        "hashtag_max": 30,
        "rate_limit_per_day": 50,
        "account_limit_per_day": 10,
        "api_version": "v1",
    }
    world.specs["x"] = make_spec(Platform.X, **optional)

    updated = await make_service(world).update_spec(Platform.X, update_request(**{alias: None}), USER)

    stored = world.specs["x"]
    assert getattr(stored, column) is None
    assert getattr(updated, column) is None
    for name, value in optional.items():
        if name != column:
            assert getattr(stored, name) == value
    assert stored.caption_max_chars == 2_000
    assert updated.version == 2
    (audit,) = world.audits
    assert audit.metadata["changes"] == {column: None}


async def test_leaving_an_optional_limit_out_keeps_it() -> None:
    world = PublishingWorld()
    world.specs["x"] = make_spec(Platform.X, title_max_chars=100, hashtag_max=30)

    await make_service(world).update_spec(Platform.X, update_request(captionMaxChars=300), USER)

    assert world.specs["x"].title_max_chars == 100
    assert world.specs["x"].hashtag_max == 30


async def test_clearing_with_a_stale_version_is_refused_and_changes_nothing() -> None:
    world = PublishingWorld()
    world.specs["x"] = make_spec(Platform.X, title_max_chars=100)
    service = make_service(world)
    await service.update_spec(Platform.X, update_request(captionMaxChars=300), USER)

    with pytest.raises(PlatformSpecVersionConflictError):
        await service.update_spec(Platform.X, update_request(titleMaxChars=None), USER)

    assert world.specs["x"].title_max_chars == 100


def test_the_update_request_tells_an_absent_field_from_a_null_one() -> None:
    absent = update_request(captionMaxChars=300)
    cleared = update_request(titleMaxChars=None)

    assert "title_max_chars" not in absent.model_fields_set
    assert "title_max_chars" in cleared.model_fields_set
    assert cleared.title_max_chars is None


async def test_a_stale_version_or_unknown_platform_is_refused() -> None:
    world = PublishingWorld()
    world.specs["x"] = make_spec(Platform.X)
    service = make_service(world)
    await service.update_spec(Platform.X, update_request(captionMaxChars=300), USER)

    with pytest.raises(PlatformSpecVersionConflictError):
        await service.update_spec(Platform.X, update_request(captionMaxChars=400), USER)
    with pytest.raises(PlatformSpecNotFoundError):
        await service.update_spec(Platform.GHOST, update_request(captionMaxChars=400), USER)
    assert world.specs["x"].caption_max_chars == 300


async def test_an_edit_that_breaks_a_cross_field_rule_is_a_validation_problem() -> None:
    world = PublishingWorld()
    world.specs["x"] = make_spec(Platform.X, max_duration_ms=120_000)
    service = make_service(world)

    with pytest.raises(PlatformSpecInvalidError) as raised:
        await service.update_spec(Platform.X, update_request(minDurationMs=500_000), USER)

    assert raised.value.errors
    assert world.specs["x"].min_duration_ms == 0
    assert world.specs["x"].version == 1
    assert world.audits == []


async def test_replacing_the_metadata_keeps_the_sources_and_the_verification_date() -> None:
    world = PublishingWorld()
    world.specs["x"] = make_spec(Platform.X)
    metadata = SpecMetadata(source_urls=["https://docs.x.com/limits"], verified_on=date(2026, 11, 3))

    updated = await make_service(world).update_spec(Platform.X, update_request(metadata=metadata), USER)

    assert updated.metadata["verifiedOn"] == "2026-11-03"
    assert updated.metadata["sourceUrls"] == ["https://docs.x.com/limits"]


@pytest.mark.parametrize(
    "body",
    [
        {"version": 1},
        {"version": 0, "captionMaxChars": 10},
        {"version": 1, "isEnabled": None},
        {"version": 1, "captionMaxChars": None},
        {"version": 1, "maxDurationMs": None},
        {"version": 1, "rateLimitPerHour": None},
        {"version": 1, "minDurationMs": None},
        {"version": 1, "aspects": []},
        {"version": 1, "captionMaxChars": 0},
        {"version": 1, "unknown": 1},
        {"version": 1, "metadata": {"sourceUrls": ["https://a.example/b"]}},
    ],
)
def test_the_update_request_rejects_empty_unbounded_and_unknown_changes(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PlatformSpecUpdateRequest.model_validate(body)
