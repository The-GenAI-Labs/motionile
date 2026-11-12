from typing import Any

import pytest
from tests.unit.modules.brand.support import LOGO_SVG, OTHER, USER, Harness, build_harness, logo_png

from motionile.engine.safety import UNAVAILABLE_REASON, Decision, SafetyVerdict, SubjectType
from motionile.modules.brand.exceptions import (
    BrandFontUnavailableError,
    BrandListTooLongError,
    BrandLogoRequiredError,
    BrandProfileLimitError,
    BrandProfileNameTakenError,
    BrandProfileNotFoundError,
    LogoInvalidError,
    PaletteContrastLowError,
    PronunciationDuplicateError,
    SvgUnsafeError,
)
from motionile.modules.brand.schemas import (
    BrandProfileCreateRequest,
    BrandProfileUpdateRequest,
    PaletteCheckRequest,
)
from motionile.modules.safety import (
    ContentBlockedError,
    ImageUploadsUnavailableError,
    MalwareDetectedError,
    SafetyUnavailableError,
)


@pytest.fixture
def harness() -> Harness:
    return build_harness()


def create(name: str = "Acme", **fields: Any) -> BrandProfileCreateRequest:
    return BrandProfileCreateRequest.model_validate({"name": name, **fields})


def update(**fields: Any) -> BrandProfileUpdateRequest:
    return BrandProfileUpdateRequest.model_validate(fields)


async def test_the_first_profile_becomes_the_default_with_compliant_defaults(harness: Harness) -> None:
    first = await harness.service.create_profile(USER, create(niche="Fintech"))
    second = await harness.service.create_profile(USER, create("Side project"))
    assert first.is_default
    assert not second.is_default
    assert first.heading_font == "inter"
    assert first.caption_style.background == "box"
    assert first.logo is None
    assert first.pronunciation_sync.status == "none"
    assert {subject.subject_type for subject in harness.safety.texts} == {SubjectType.BRAND_TEXT}
    assert any(subject.text == "Fintech" for subject in harness.safety.texts)


async def test_a_new_default_replaces_the_old_one(harness: Harness) -> None:
    first = await harness.service.create_profile(USER, create())
    second = await harness.service.create_profile(USER, create("Other", is_default=True))
    assert second.is_default
    assert not (await harness.service.get_profile(USER, first.id)).is_default
    switched = await harness.service.set_default(USER, first.id)
    assert switched.is_default
    assert not (await harness.service.get_profile(USER, second.id)).is_default


async def test_profile_limit_and_unique_names_are_enforced(harness: Harness) -> None:
    await harness.service.create_profile(USER, create("A"))
    with pytest.raises(BrandProfileNameTakenError):
        await harness.service.create_profile(USER, create("a"))
    await harness.service.create_profile(USER, create("B"))
    await harness.service.create_profile(USER, create("C"))
    with pytest.raises(BrandProfileLimitError):
        await harness.service.create_profile(USER, create("D"))
    await harness.service.create_profile(OTHER, create("A"))


async def test_disabled_or_unknown_fonts_are_refused(harness: Harness) -> None:
    harness.world.fonts["poppins"].is_enabled = False
    with pytest.raises(BrandFontUnavailableError) as raised:
        await harness.service.create_profile(USER, create(heading_font="poppins"))
    assert raised.value.extensions == {"font": "poppins"}
    with pytest.raises(BrandFontUnavailableError):
        await harness.service.create_profile(USER, create(body_font="comic-sans"))


async def test_low_contrast_palettes_and_caption_styles_are_refused(harness: Harness) -> None:
    palette = {
        "background": "#0A0A0A",
        "surface": "#171717",
        "text": "#FAFAFA",
        "mutedText": "#333333",
        "accent": "#E5E5E5",
        "secondary": "#8A8A8A",
    }
    with pytest.raises(PaletteContrastLowError) as raised:
        await harness.service.create_profile(USER, create(palette=palette))
    assert "muted_text/background" in str(raised.value.extensions["failures"])
    faint_box = {"font": "inter", "textColor": "#FFFFFF", "backgroundColor": "#000000", "backgroundOpacityPercent": 10}
    with pytest.raises(PaletteContrastLowError):
        await harness.service.create_profile(USER, create(captionStyle=faint_box))


async def test_logo_features_need_a_logo(harness: Harness) -> None:
    with pytest.raises(BrandLogoRequiredError):
        await harness.service.create_profile(USER, create(watermark={"enabled": True}))


async def test_pronunciation_lists_are_bounded_and_unique(harness: Harness) -> None:
    entries = [{"term": "SQL", "spokenAs": "sequel"}, {"term": "sql", "spokenAs": "S Q L"}]
    with pytest.raises(PronunciationDuplicateError):
        await harness.service.create_profile(USER, create(pronunciations=entries))
    many = [{"term": f"T{index}", "spokenAs": "tee"} for index in range(21)]
    with pytest.raises(BrandListTooLongError) as raised:
        await harness.service.create_profile(USER, create(pronunciations=many))
    assert raised.value.extensions == {"field": "pronunciations", "max": 20}


async def test_blocked_or_unavailable_safety_checks_refuse_the_write(harness: Harness) -> None:
    harness.safety.text_verdict = SafetyVerdict(Decision.BLOCK, "hate", None)
    with pytest.raises(ContentBlockedError):
        await harness.service.create_profile(USER, create())
    harness.safety.text_verdict = SafetyVerdict(Decision.BLOCK, UNAVAILABLE_REASON, None)
    with pytest.raises(SafetyUnavailableError):
        await harness.service.create_profile(USER, create())
    assert harness.world.profiles == {}


async def test_pronunciations_are_moderated_and_queued_for_dictionary_sync(harness: Harness) -> None:
    profile = await harness.service.create_profile(
        USER, create(pronunciations=[{"term": "Motionile", "spokenAs": "Mo shun ile"}])
    )
    assert profile.pronunciation_sync.status == "pending"
    assert harness.syncs == [(USER, profile.id)]
    pronounced = [subject for subject in harness.safety.texts if subject.subject_type is SubjectType.PRONUNCIATION]
    assert pronounced[0].text == "Motionile: Mo shun ile"


async def test_updates_change_only_the_given_fields(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create(niche="Fintech", audience="Founders"))
    harness.safety.texts.clear()
    updated = await harness.service.update_profile(
        USER, profile.id, update(niche=None, defaultHashtags=["#Launch", "launch", "Build"])
    )
    assert updated.niche is None
    assert updated.audience == "Founders"
    assert updated.default_hashtags == ["Launch", "Build"]
    assert [subject.text for subject in harness.safety.texts] == ["Launch\nBuild"]


async def test_clearing_pronunciations_clears_the_sync_state(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create(pronunciations=[{"term": "A", "spokenAs": "ay"}]))
    updated = await harness.service.update_profile(USER, profile.id, update(pronunciations=[]))
    assert updated.pronunciation_sync.status == "none"
    assert harness.syncs == [(USER, profile.id)]


async def test_profiles_of_other_users_are_invisible(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    for action in (
        harness.service.get_profile(OTHER, profile.id),
        harness.service.update_profile(OTHER, profile.id, update(niche="x")),
        harness.service.delete_profile(OTHER, profile.id),
        harness.service.set_default(OTHER, profile.id),
        harness.service.upload_logo(OTHER, profile.id, logo_png()),
        harness.service.suggest_palette(OTHER, profile.id),
    ):
        with pytest.raises(BrandProfileNotFoundError):
            await action
    with pytest.raises(BrandProfileNotFoundError):
        await harness.service.resolve_for_job(OTHER, profile.id)


async def test_listing_pages_newest_first(harness: Harness) -> None:
    names = ["A", "B", "C"]
    for name in names:
        await harness.service.create_profile(USER, create(name))
    first = await harness.service.list_profiles(USER, None, 2)
    assert [item.name for item in first.items] == ["C", "B"]
    assert first.next_cursor is not None
    rest = await harness.service.list_profiles(USER, first.next_cursor, 2)
    assert [item.name for item in rest.items] == ["A"]
    assert rest.next_cursor is None


async def test_a_png_logo_is_screened_normalized_and_stored_privately(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    view = await harness.service.upload_logo(USER, profile.id, logo_png())
    assert view.logo is not None
    assert view.logo.format == "png"
    assert (view.logo.width, view.logo.height) == (240, 120)
    assert view.logo.svg_url is None
    keys = sorted(harness.storage.objects)
    assert len(keys) == 2
    assert all(key.startswith(f"brand/u/{USER}/{profile.id}/logo-") for key in keys)
    assert view.logo.url.startswith(f"memory://brand/u/{USER}/{profile.id}/logo-display-")
    (subject, media_type, is_image, _) = harness.safety.uploads[0]
    assert (subject.subject_type, subject.subject_id, media_type, is_image) == (
        SubjectType.LOGO,
        profile.id,
        "image/png",
        True,
    )


async def test_replacing_a_logo_removes_the_previous_files(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    await harness.service.upload_logo(USER, profile.id, logo_png())
    first_keys = set(harness.storage.objects)
    await harness.service.upload_logo(USER, profile.id, logo_png(300, 100))
    assert first_keys.isdisjoint(harness.storage.objects)
    assert len(harness.storage.objects) == 2


async def test_an_svg_logo_is_sanitized_rasterized_and_screened_twice(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    view = await harness.service.upload_logo(USER, profile.id, LOGO_SVG)
    assert view.logo is not None
    assert view.logo.format == "svg"
    assert view.logo.svg_url is not None
    assert [(media, image) for _, media, image, _ in harness.safety.uploads] == [
        ("image/svg+xml", False),
        ("image/png", True),
    ]
    svg_key = next(key for key in harness.storage.objects if key.endswith(".svg"))
    assert harness.storage.objects[svg_key].data != LOGO_SVG
    assert harness.storage.objects[svg_key].data.startswith(b"<svg ")


async def test_unsafe_or_invalid_logos_are_refused(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    script = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><script>alert(1)</script></svg>'
    with pytest.raises(SvgUnsafeError) as unsafe:
        await harness.service.upload_logo(USER, profile.id, script)
    assert unsafe.value.extensions == {"reason": "svg_script"}
    with pytest.raises(LogoInvalidError) as invalid:
        await harness.service.upload_logo(USER, profile.id, b"GIF89a")
    assert invalid.value.extensions == {"reason": "logo_type_unsupported"}
    assert harness.storage.objects == {}


async def test_malware_verdicts_stop_the_upload_before_parsing(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    harness.safety.upload_verdicts.append(SafetyVerdict(Decision.BLOCK, "upload_malware_detected", None))
    with pytest.raises(MalwareDetectedError):
        await harness.service.upload_logo(USER, profile.id, b"<svg not even xml")
    assert harness.storage.objects == {}


async def test_image_uploads_fail_closed_without_a_child_safety_provider() -> None:
    harness = build_harness(image_uploads_enabled=False)
    profile = await harness.service.create_profile(USER, create())
    with pytest.raises(ImageUploadsUnavailableError):
        await harness.service.logo_limit(USER, profile.id)
    with pytest.raises(ImageUploadsUnavailableError):
        await harness.service.upload_logo(USER, profile.id, logo_png())
    assert harness.safety.uploads == []


async def test_removing_the_logo_switches_off_logo_features(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    await harness.service.upload_logo(USER, profile.id, logo_png())
    await harness.service.update_profile(USER, profile.id, update(watermark={"enabled": True}, intro={"enabled": True}))
    view = await harness.service.delete_logo(USER, profile.id)
    assert view.logo is None
    assert not view.watermark.enabled
    assert not view.intro.enabled
    assert harness.storage.objects == {}


async def test_a_palette_is_suggested_from_the_logo(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create())
    with pytest.raises(BrandLogoRequiredError):
        await harness.service.suggest_palette(USER, profile.id)
    await harness.service.upload_logo(USER, profile.id, logo_png())
    suggestion = await harness.service.suggest_palette(USER, profile.id)
    assert suggestion.report.passes
    assert abs(sum(swatch.share for swatch in suggestion.swatches) - 1) < 1e-9


def test_palette_checks_report_every_pair(harness: Harness) -> None:
    request = PaletteCheckRequest.model_validate(
        {
            "palette": {
                "background": "#FFFFFF",
                "surface": "#F5F5F5",
                "text": "#111111",
                "mutedText": "#555555",
                "accent": "#2563EB",
                "secondary": "#B45309",
            },
            "captionStyle": {"font": "inter", "textColor": "#FFFFFF", "backgroundColor": "#000000"},
        }
    )
    report = harness.service.check_palette(request)
    assert report.passes
    assert len(report.checks) == 10


async def test_deleting_a_profile_removes_its_files_and_archives_its_dictionary(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create(pronunciations=[{"term": "A", "spokenAs": "ay"}]))
    await harness.syncer.sync(USER, profile.id)
    await harness.service.upload_logo(USER, profile.id, logo_png())
    await harness.service.delete_profile(USER, profile.id)
    assert harness.storage.objects == {}
    assert harness.world.profiles == {}
    assert len(harness.archives) == 1


async def test_jobs_resolve_the_default_profile_into_tokens_and_rules(harness: Harness) -> None:
    assert await harness.service.resolve_for_job(USER, None) is None
    profile = await harness.service.create_profile(
        USER,
        create(
            headingFont="poppins",
            toneNotes="Warm",
            bannedWords=["cheap"],
            pronunciations=[{"term": "Motionile", "spokenAs": "Mo shun ile"}],
        ),
    )
    await harness.service.upload_logo(USER, profile.id, logo_png())
    await harness.syncer.sync(USER, profile.id)
    resolved = await harness.service.resolve_for_job(USER, None)
    assert resolved is not None
    assert resolved.profile_id == profile.id
    assert resolved.tokens.heading_family == "Poppins"
    assert resolved.tokens.body_family == "Inter"
    assert resolved.tokens.logo is not None
    assert set(resolved.tokens.logo.variants) == {"display", "thumbnail"}
    assert len(resolved.logo_asset_ids) == 2
    assert resolved.copy_rules.banned_words == ["cheap"]
    assert resolved.caption_family == "Inter"
    assert resolved.pronunciation.dictionary is not None
    assert resolved.pronunciation.entries[0].term == "Motionile"


async def test_a_disabled_font_falls_back_instead_of_failing_a_job(harness: Harness) -> None:
    profile = await harness.service.create_profile(USER, create(headingFont="poppins"))
    harness.world.fonts["poppins"].is_enabled = False
    resolved = await harness.service.resolve_for_job(USER, profile.id)
    assert resolved is not None
    assert resolved.tokens.heading_family == "Inter"


async def test_only_enabled_fonts_are_listed(harness: Harness) -> None:
    harness.world.fonts["geist"].is_enabled = False
    listed = await harness.service.list_fonts()
    assert [font.key for font in listed.items] == ["inter", "poppins"]
