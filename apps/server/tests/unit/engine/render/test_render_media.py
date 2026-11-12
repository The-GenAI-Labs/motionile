import struct
from pathlib import Path
from uuid import UUID

import pytest

from motionile.engine.brand import BrandPalette, BrandTokens, CaptionStyle, EndCard, IntroSpec, LogoRef, Watermark
from motionile.engine.render.media import (
    AssetRequest,
    RenderMedia,
    RenderMediaError,
    StagedFile,
    StagedImage,
    StagedSequence,
    bounded_credits,
    frame_number,
    is_asset_url,
    parse_asset_url,
    split_webp_frames,
)

RENDER_ID = UUID("0199eb00-0000-7000-8000-000000000001")
IMAGE_ID = UUID("0199eb00-0000-7000-8000-000000000002")
SEQUENCE_ID = UUID("0199eb00-0000-7000-8000-000000000003")
LOGO_ID = UUID("0199eb00-0000-7000-8000-000000000004")
BASE = "https://runtime.motionile.local/assets"


def webp_frame(payload: bytes) -> bytes:
    body = b"WEBP" + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def brand(*, logo: bool) -> BrandTokens:
    return BrandTokens(
        palette=BrandPalette(
            background="#101010",
            surface="#202020",
            text="#FAFAFA",
            muted_text="#A0A0A0",
            accent="#33AAFF",
            secondary="#FFAA33",
        ),
        heading_family="Poppins",
        body_family="Inter",
        logo=LogoRef(asset_id=LOGO_ID, width=400, height=200) if logo else None,
        watermark=Watermark(enabled=logo),
        intro=IntroSpec(enabled=logo),
        end_card=EndCard(enabled=True, cta_text="Follow for more"),
        caption_style=CaptionStyle(font="inter", text_color="#FFFFFF", background_color="#000000"),
    )


@pytest.fixture
def staged(tmp_path: Path) -> RenderMedia:
    image = tmp_path / "image.webp"
    image.write_bytes(webp_frame(b"image"))
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG logo")
    frames = tmp_path / "frames.webp"
    frames.write_bytes(b"".join(webp_frame(f"frame-{index}".encode()) for index in range(3)))
    return RenderMedia(
        render_id=RENDER_ID,
        brand=brand(logo=True),
        credits=("Photo by A on Pexels", "  Video by B  on Pixabay "),
        images={
            IMAGE_ID: StagedImage(
                IMAGE_ID, "photo", "A calm lake", 1920, 1080, {"16x9": StagedFile(image, "image/webp")}
            ),
            LOGO_ID: StagedImage(LOGO_ID, "logo", "", 400, 200, {"original": StagedFile(logo, "image/png")}),
        },
        sequences={
            SEQUENCE_ID: StagedSequence(
                SEQUENCE_ID, "b-roll", "Waves", 1920, 1080, 30, 3, 100, StagedFile(frames, "image/webp")
            )
        },
    )


def test_split_webp_frames_returns_each_riff_file() -> None:
    first, second = webp_frame(b"a"), webp_frame(b"bcd")

    assert split_webp_frames(first + second) == ((0, len(first)), (len(first), len(first) + len(second)))
    assert split_webp_frames(b"") == ()


@pytest.mark.parametrize(
    "data",
    [b"RIFF\x00\x00", b"JUNK\x04\x00\x00\x00WEBP", webp_frame(b"abc")[:-1], b"RIFF\x02\x00\x00\x00WEBP"],
)
def test_split_webp_frames_rejects_malformed_streams(data: bytes) -> None:
    with pytest.raises(RenderMediaError):
        split_webp_frames(data)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (f"{BASE}/{RENDER_ID}/{IMAGE_ID}/16x9", AssetRequest(str(RENDER_ID), str(IMAGE_ID), "16x9")),
        (f"{BASE}/{RENDER_ID}/{IMAGE_ID}/frame-12", AssetRequest(str(RENDER_ID), str(IMAGE_ID), "frame-12")),
        (f"{BASE}/{RENDER_ID}/{IMAGE_ID}/16x9?x=1", None),
        (f"{BASE}/{RENDER_ID}/{IMAGE_ID}/16x9#f", None),
        (f"{BASE}/{RENDER_ID}/../{IMAGE_ID}/16x9", None),
        (f"{BASE}/{RENDER_ID}/{IMAGE_ID}", None),
        (f"{BASE}/{RENDER_ID}/{IMAGE_ID}/a/b", None),
        (f"{BASE}/{str(RENDER_ID).upper()}/{IMAGE_ID}/16x9", None),
        (f"https://runtime.motionile.local.evil.test/assets/{RENDER_ID}/{IMAGE_ID}/16x9", None),
        (f"http://runtime.motionile.local/assets/{RENDER_ID}/{IMAGE_ID}/16x9", None),
        (f"https://runtime.motionile.local/v1.1/{RENDER_ID}/{IMAGE_ID}/16x9", None),
    ],
)
def test_parse_asset_url_accepts_only_canonical_asset_paths(url: str, expected: AssetRequest | None) -> None:
    assert parse_asset_url(url) == expected


def test_asset_urls_are_recognised_on_the_runtime_origin_only() -> None:
    assert is_asset_url(f"{BASE}/anything")
    assert not is_asset_url("https://evil.test/assets/x")
    assert not is_asset_url("https://runtime.motionile.local/v1.1/base.css")


@pytest.mark.parametrize(("variant", "expected"), [("frame-0", 0), ("frame-42", 42), ("frame-01", None), ("x", None)])
def test_frame_numbers(variant: str, expected: int | None) -> None:
    assert frame_number(variant) == expected


async def test_serve_returns_staged_images_and_single_frames(staged: RenderMedia) -> None:
    image = await staged.serve(AssetRequest(str(RENDER_ID), str(IMAGE_ID), "16x9"))
    frame = await staged.serve(AssetRequest(str(RENDER_ID), str(SEQUENCE_ID), "frame-2"))
    logo = await staged.serve(AssetRequest(str(RENDER_ID), str(LOGO_ID), "original"))

    assert image is not None
    assert image.body == webp_frame(b"image")
    assert image.headers["Content-Type"] == "image/webp"
    assert image.headers["X-Content-Type-Options"] == "nosniff"
    assert frame is not None
    assert frame.body == webp_frame(b"frame-2")
    assert logo is not None
    assert logo.content_type == "image/png"


@pytest.mark.parametrize(
    "request_",
    [
        AssetRequest("0199eb00-0000-7000-8000-000000000099", str(IMAGE_ID), "16x9"),
        AssetRequest(str(RENDER_ID), "0199eb00-0000-7000-8000-000000000099", "16x9"),
        AssetRequest(str(RENDER_ID), str(IMAGE_ID), "9x16"),
        AssetRequest(str(RENDER_ID), str(SEQUENCE_ID), "frame-3"),
        AssetRequest(str(RENDER_ID), str(SEQUENCE_ID), "16x9"),
        AssetRequest(str(RENDER_ID), "not-a-uuid", "16x9"),
    ],
)
async def test_serve_refuses_everything_that_is_not_staged(staged: RenderMedia, request_: AssetRequest) -> None:
    assert await staged.serve(request_) is None


async def test_verify_checks_the_frame_count(tmp_path: Path) -> None:
    frames = tmp_path / "frames.webp"
    frames.write_bytes(webp_frame(b"only"))
    media = RenderMedia(
        RENDER_ID,
        sequences={
            SEQUENCE_ID: StagedSequence(
                SEQUENCE_ID, "b-roll", "Waves", 10, 10, 30, 2, 66, StagedFile(frames, "image/webp")
            )
        },
    )

    with pytest.raises(RenderMediaError, match="holds 1 frames, not 2"):
        await media.verify()


def test_payloads_describe_brand_assets_and_the_logo_separately(staged: RenderMedia) -> None:
    payload = staged.media_payload()
    brand_payload = staged.brand_payload()

    assert payload["renderId"] == str(RENDER_ID)
    assert set(payload["assets"]) == {str(IMAGE_ID), str(SEQUENCE_ID)}
    assert payload["assets"][str(IMAGE_ID)]["variants"] == ["16x9"]
    assert payload["assets"][str(SEQUENCE_ID)]["frameCount"] == 3
    assert payload["logo"] == {"assetId": str(LOGO_ID), "variant": "original", "width": 400, "height": 200}
    assert brand_payload is not None
    assert brand_payload["headingFamily"] == "Poppins"
    assert brand_payload["palette"]["mutedText"] == "#A0A0A0"
    assert brand_payload["credits"] == ["Photo by A on Pexels", "Video by B on Pixabay"]


def test_a_brand_logo_must_be_staged() -> None:
    with pytest.raises(RenderMediaError, match="logo is not staged"):
        RenderMedia(RENDER_ID, brand=brand(logo=True))


def test_media_without_a_brand_has_no_brand_payload() -> None:
    media = RenderMedia(RENDER_ID)

    assert media.brand_payload() is None
    assert media.media_payload()["logo"] is None


@pytest.mark.parametrize("content_type", ["image/svg+xml", "text/html", "application/octet-stream"])
def test_only_raster_media_can_be_staged(tmp_path: Path, content_type: str) -> None:
    with pytest.raises(RenderMediaError):
        StagedFile(tmp_path / "x", content_type)


def test_images_need_known_variants(tmp_path: Path) -> None:
    with pytest.raises(RenderMediaError, match="unknown variants"):
        StagedImage(IMAGE_ID, "photo", "x", 10, 10, {"4x3": StagedFile(tmp_path / "x", "image/webp")})
    with pytest.raises(RenderMediaError, match="no staged variant"):
        StagedImage(IMAGE_ID, "photo", "x", 10, 10, {})


def test_credits_are_bounded() -> None:
    lines = bounded_credits([f"credit {index}" for index in range(20)] + ["   "])

    assert len(lines) == 12
    assert bounded_credits(["x" * 500])[0] == "x" * 160
