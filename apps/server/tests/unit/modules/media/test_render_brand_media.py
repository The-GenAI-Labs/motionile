import struct
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError
from tests.fakes.storage import StoredObject
from tests.unit.modules.media.render_support import Rig, build_rig, render_options, request_options
from tests.unit.modules.media.support import USER_A, USER_B

from motionile.engine.audio.narration import silent_scene
from motionile.engine.audio.subtitles import AssCaptionStyle
from motionile.engine.brand.pronunciation import PronunciationPlan
from motionile.engine.render.runtime import RuntimeVersion
from motionile.modules.media.pipeline.captions import caption_style
from motionile.modules.media.pipeline.stages.voicing import card_scene_ms
from motionile.modules.media.render_options import RenderOptions

V1_1_COMPOSITION = (
    '<!doctype html><html><head><link rel="stylesheet" href="https://runtime.motionile.local/v1.1/base.css">'
    '<script src="https://runtime.motionile.local/v1.1/motionile.js"></script></head><body>'
    '<section data-scene="brand-intro"></section><section data-scene="intro"></section>'
    '<section data-scene="outro"></section><section data-scene="brand-outro"></section></body></html>'
)
V1_COMPOSITION = V1_1_COMPOSITION.replace("/v1.1/", "/v1/")


def webp_frame(payload: bytes) -> bytes:
    body = b"WEBP" + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def brand_payload(logo_id: UUID, *, intro: bool = True, outro: bool = True) -> dict[str, Any]:
    return {
        "tokens": {
            "palette": {
                "background": "#101010",
                "surface": "#202020",
                "text": "#FAFAFA",
                "mutedText": "#A0A0A0",
                "accent": "#33AAFF",
                "secondary": "#FFAA33",
            },
            "headingFamily": "Poppins",
            "bodyFamily": "Inter",
            "logo": {"assetId": str(logo_id), "width": 400, "height": 200},
            "watermark": {"enabled": True},
            "intro": {"enabled": intro, "durationMs": 1500},
            "endCard": {"enabled": outro, "ctaText": "Follow", "durationMs": 2500},
            "captionStyle": {"font": "poppins", "textColor": "#FFFFFF", "backgroundColor": "#000000"},
        },
        "credits": ["Photo by A on Pexels"],
    }


def stage_assets(rig: Rig, owner: UUID) -> tuple[UUID, UUID, UUID, UUID]:
    logo = rig.world.add_asset(
        f"brand/u/{owner}/p/logo-original.png", owner=owner, kind="logo", content_type="image/png"
    )
    variant = rig.world.add_asset(
        f"media/u/{owner}/scene-media/a/16x9.webp", owner=owner, kind="scene_image", content_type="image/webp"
    )
    sequence = rig.world.add_asset(
        f"private/u/{owner}/scene-media/b/frames.webps", owner=owner, kind="scene_sequence", content_type="image/webp"
    )
    rig.storage.objects[logo.storage_key] = StoredObject(
        b"\x89PNGlogo", "image/png", {}, rig.world.assets[logo.id].created_at
    )
    rig.storage.objects[variant.storage_key] = StoredObject(webp_frame(b"still"), "image/webp", {}, logo.created_at)
    frames = b"".join(webp_frame(f"f{index}".encode()) for index in range(3))
    rig.storage.objects[sequence.storage_key] = StoredObject(frames, "image/webp", {}, logo.created_at)
    image_id = UUID("0199eb00-0000-7000-8000-0000000000c1")
    return logo.id, variant.id, sequence.id, image_id


def branded_options(rig: Rig, owner: UUID = USER_A, **overrides: object) -> RenderOptions:
    logo, variant, sequence, image_id = stage_assets(rig, owner)
    return render_options(
        runtimeVersion="1.1",
        brand=brand_payload(logo),
        assets=[
            {
                "assetId": str(image_id),
                "kind": "image",
                "role": "photo",
                "altText": "Lake",
                "variants": {"16:9": str(variant)},
            },
            {
                "assetId": str(sequence),
                "kind": "sequence",
                "role": "b-roll",
                "altText": "Waves",
                "fps": 24,
                "frameCount": 3,
                "durationMs": 125,
            },
        ],
        pronunciation={"entries": [{"term": "Motionile", "spokenAs": "motion isle"}]},
        **overrides,
    )


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return build_rig(tmp_path / "work")


def test_options_default_to_runtime_v1_without_media() -> None:
    options = render_options()

    assert options.runtime_version == "1"
    assert options.engine_runtime is RuntimeVersion.V1
    assert options.scene_ids == ["intro", "outro"]
    assert options.brand is None
    assert options.intro_ms is None


def test_brand_or_assets_require_runtime_v1_1() -> None:
    with pytest.raises(ValidationError, match=r"runtimeVersion 1.1"):
        request_options(brand=brand_payload(UUID(int=1)))


def test_brand_scenes_wrap_the_narrated_scenes(rig: Rig) -> None:
    options = branded_options(rig)

    assert options.scene_ids == ["brand-intro", "intro", "outro", "brand-outro"]
    assert options.narrated_scene_ids == ["intro", "outro"]
    assert (options.intro_ms, options.outro_ms) == (1500, 2500)
    assert isinstance(options.pronunciation, PronunciationPlan)


def test_reserved_scene_ids_are_refused_in_the_narration() -> None:
    scenes = [{"sceneId": "brand-intro", "text": "Hello."}]

    with pytest.raises(ValidationError, match="reserved"):
        request_options(narration={"mode": "synthesize", "voiceId": str(UUID(int=7)), "scenes": scenes})


def test_the_logo_cannot_double_as_a_scene_asset() -> None:
    logo = UUID(int=9)
    asset = {"assetId": str(logo), "kind": "image", "role": "photo", "altText": "x", "variants": {"16:9": str(logo)}}

    with pytest.raises(ValidationError, match="logo"):
        request_options(runtimeVersion="1.1", brand=brand_payload(logo), assets=[asset])


def test_caption_style_resolves_the_brand_font_family(rig: Rig) -> None:
    options = branded_options(rig)

    style = caption_style(options.brand_tokens)

    assert style == AssCaptionStyle(latin_font="Poppins", devanagari_font="Poppins", background_opacity_percent=70)
    assert caption_style(None) is None


async def test_a_branded_render_stages_media_and_voices_silent_brand_scenes(rig: Rig) -> None:
    options = branded_options(rig, burnInSubtitles=True)
    render_id = await rig.queue_render(options, V1_1_COMPOSITION)

    await rig.pipeline.run(render_id)

    render = rig.render(render_id)
    assert render.status == "completed", render.error_message
    voicing = render.checkpoints["voicing"]
    assert voicing["brandMs"] == 1500 + 400 + 2500
    assert voicing["sourcesCardMs"] == 0
    assert rig.speech.calls == ["Every video begins with a question.", "Then it answers it."]
    assert all(plan == options.pronunciation for plan in rig.speech.pronunciations)
    staged = [media for media in rig.toolchain.media_seen if media is not None]
    assert staged
    assert len(staged) == len(rig.toolchain.media_seen)
    media = staged[0]
    assert media.render_id == render_id
    assert media.logo is not None
    assert media.credits == ("Photo by A on Pexels",)
    assert set(media.media_payload()["assets"]) == {str(asset.asset_id) for asset in options.assets}
    assert rig.toolchain.font_versions == [RuntimeVersion.V1_1, RuntimeVersion.V1_1]
    ass = rig.toolchain.assembled_jobs[0].ass_path
    assert ass is not None


async def test_media_of_another_user_fails_the_render(rig: Rig) -> None:
    options = branded_options(rig, owner=USER_B)
    render_id = await rig.queue_render(options, V1_1_COMPOSITION)

    await rig.pipeline.run(render_id)

    render = rig.render(render_id)
    assert render.status == "failed"
    assert render.error_code == "unsupported_composition"
    assert "not available" in (render.error_message or "")


async def test_a_v1_composition_cannot_take_brand_options(rig: Rig) -> None:
    render_id = await rig.queue_render(branded_options(rig), V1_COMPOSITION)

    await rig.pipeline.run(render_id)

    render = rig.render(render_id)
    assert render.status == "failed"
    assert render.error_code == "unsupported_composition"
    assert rig.speech.calls == []


def test_the_sources_card_milliseconds_include_its_padding_unless_it_closes_the_video() -> None:
    closing = [silent_scene("intro", 900), silent_scene("sources", 3300)]
    before_outro = [silent_scene("intro", 900), silent_scene("sources", 3300), silent_scene("brand-outro", 2500)]

    assert card_scene_ms(closing, 400) == 3300
    assert card_scene_ms(before_outro, 400) == 3300 + 400
    assert card_scene_ms([silent_scene("intro", 900)], 400) == 0
