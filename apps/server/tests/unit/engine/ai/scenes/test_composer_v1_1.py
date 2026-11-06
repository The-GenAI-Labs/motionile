from uuid import UUID

import pytest
from tests.scene_support import make_storyboard

from motionile.engine.ai.scenes.composer import ComposeError, compose, composed_scene_ids
from motionile.engine.ai.scenes.models import SceneModule, StaticFindingCode
from motionile.engine.ai.scenes.static_checks import check_scene_module
from motionile.engine.ai.scenes.style_tokens import STYLE_TOKEN_SETS
from motionile.engine.brand import BrandPalette, BrandTokens, CaptionStyle, EndCard, IntroSpec, LogoRef
from motionile.engine.media import SceneAssetRef
from motionile.engine.render.sanitize import sanitize_composition

IMAGE_ID = UUID("0199eb00-0000-7000-8000-0000000000a1")
VARIANT_ID = UUID("0199eb00-0000-7000-8000-0000000000a2")
LOGO_ID = UUID("0199eb00-0000-7000-8000-0000000000a3")


def module(scene_id: str, builder: str = "ctx.timeline.set({}, {}, 0);") -> SceneModule:
    return SceneModule(scene_id=scene_id, builder=builder)


def tokens(*, intro: bool, outro: bool) -> BrandTokens:
    return BrandTokens(
        palette=BrandPalette(
            background="#101010",
            surface="#202020",
            text="#fafafa",
            muted_text="#a0a0a0",
            accent="#33aaff",
            secondary="#ffaa33",
        ),
        heading_family="Poppins",
        body_family="Inter",
        logo=LogoRef(asset_id=LOGO_ID, width=200, height=100),
        intro=IntroSpec(enabled=intro),
        end_card=EndCard(enabled=outro, cta_text="Subscribe"),
        caption_style=CaptionStyle(font="inter", text_color="#ffffff", background_color="#000000"),
    )


ASSET = SceneAssetRef(asset_id=IMAGE_ID, kind="image", role="photo", alt_text="A lake", variants={"16:9": VARIANT_ID})


def test_a_plain_composition_still_uses_runtime_v1() -> None:
    storyboard = make_storyboard(["intro", "outro"])

    html = compose([module("intro"), module("outro")], storyboard, STYLE_TOKEN_SETS["minimal-dark"])

    assert "https://runtime.motionile.local/v1/base.css" in html
    assert "/v1.1/" not in html


def test_brand_or_assets_switch_to_runtime_v1_1_and_add_brand_scenes() -> None:
    storyboard = make_storyboard(["intro", "outro"])
    brand = tokens(intro=True, outro=True)
    modules = [module("intro"), module("outro")]

    html = compose(modules, storyboard, STYLE_TOKEN_SETS["minimal-dark"], brand=brand, assets=[ASSET])

    assert "https://runtime.motionile.local/v1.1/base.css" in html
    assert "https://runtime.motionile.local/v1.1/motionile.js" in html
    assert "Motionile.templates.logoReveal(ctx);" in html
    assert "Motionile.templates.endCard(ctx);" in html
    assert 'id="mo-style-tokens"' not in html
    expected = ["brand-intro", "intro", "outro", "brand-outro"]
    assert composed_scene_ids(storyboard, brand) == expected
    result = sanitize_composition(html, scene_ids=expected)
    assert result.findings == ()
    assert result.runtime_version == "v1.1"
    assert compose(list(reversed(modules)), storyboard, STYLE_TOKEN_SETS["minimal-dark"], brand=brand) == compose(
        modules, storyboard, STYLE_TOKEN_SETS["minimal-dark"], brand=brand
    )


def test_assets_alone_use_v1_1_without_brand_scenes() -> None:
    storyboard = make_storyboard(["intro", "outro"])

    html = compose([module("intro"), module("outro")], storyboard, STYLE_TOKEN_SETS["minimal-dark"], assets=[ASSET])

    assert "/v1.1/base.css" in html
    assert "brand-intro" not in html
    assert composed_scene_ids(storyboard) == ["intro", "outro"]


def test_only_enabled_brand_scenes_are_added() -> None:
    storyboard = make_storyboard(["intro", "outro"])

    assert composed_scene_ids(storyboard, tokens(intro=False, outro=True)) == ["intro", "outro", "brand-outro"]
    assert composed_scene_ids(storyboard, tokens(intro=True, outro=False)) == ["brand-intro", "intro", "outro"]


def test_storyboard_scenes_cannot_take_reserved_ids() -> None:
    storyboard = make_storyboard(["brand-intro", "outro"])

    with pytest.raises(ComposeError, match="reserved"):
        compose(
            [module("brand-intro"), module("outro")],
            storyboard,
            STYLE_TOKEN_SETS["minimal-dark"],
            brand=tokens(intro=True, outro=False),
        )


def test_duplicate_assets_are_refused() -> None:
    storyboard = make_storyboard(["intro", "outro"])

    with pytest.raises(ComposeError, match="unique"):
        compose([module("intro"), module("outro")], storyboard, STYLE_TOKEN_SETS["minimal-dark"], assets=[ASSET, ASSET])


def codes(builder: str, available: set[str]) -> list[StaticFindingCode]:
    return [finding.code for finding in check_scene_module(module("intro", builder), available_assets=available)]


def test_media_calls_need_a_literal_available_asset_id() -> None:
    asset = str(IMAGE_ID)
    good = f'const photo = ctx.image("{asset}", {{ fit: "contain" }}); ctx.root.append(photo);'
    sequence = f'ctx.root.append(ctx.sequence("{asset}", {{ start: 0.5, loop: true }}));'
    dynamic = 'const id = "x"; ctx.root.append(ctx.image(id));'
    unknown = 'ctx.root.append(ctx.image("0199eb00-0000-7000-8000-0000000000ff"));'

    assert codes(good, {asset}) == []
    assert codes(sequence, {asset}) == []
    assert codes(dynamic, {asset}) == [StaticFindingCode.ASSET_REFERENCE]
    assert codes(unknown, {asset}) == [StaticFindingCode.ASSET_UNKNOWN]
    assert codes(good, set()) == [StaticFindingCode.ASSET_UNKNOWN]


def test_shadowed_ctx_names_are_not_media_calls() -> None:
    builder = 'const other = { image: () => 1 }; other.image("anything");'

    assert codes(builder, set()) == []
