import json
from pathlib import Path
from typing import cast

import pytest
from tests.skill_support import compose_example
from tests.unit.engine.ai.skills.support import all_examples, example_id

from motionile.engine.ai.scenes.static_checks import runtime_asset_ids
from motionile.engine.ai.scenes.style_tokens import DEFAULT_STYLE_TOKENS, STYLE_TOKEN_SETS, StyleTokens
from motionile.engine.ai.skills.examples import SkillExample
from motionile.engine.render.models import Aspect, ValidationReport
from motionile.engine.render.sandbox import RenderSandbox, RuntimeAssetKind, RuntimeAssetPayload
from motionile.engine.render.sanitize import sanitize_composition
from motionile.engine.render.validate import validate_composition

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

SEED = 20261024
SEEDED_ASSETS = Path(__file__).resolve().parents[5] / "seeds" / "runtime_assets"
CONTENT_TYPES = {
    ".json": "application/json",
    ".glb": "model/gltf-binary",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}
EXAMPLES = all_examples()
EXAMPLE_IDS = [example_id(example) for example in EXAMPLES]
STYLES = [pytest.param(tokens, id=slug) for slug, tokens in STYLE_TOKEN_SETS.items() if tokens.has_overrides]


def seeded_payload(slug: str) -> RuntimeAssetPayload:
    record = json.loads((SEEDED_ASSETS / slug / "licence.json").read_text(encoding="utf-8"))
    asset = SEEDED_ASSETS / slug / str(record["file"])
    return RuntimeAssetPayload(
        kind=cast("RuntimeAssetKind", record["kind"]),
        content_type=CONTENT_TYPES[asset.suffix],
        body=asset.read_bytes(),
    )


def staged_assets(example: SkillExample) -> dict[str, RuntimeAssetPayload]:
    return {slug: seeded_payload(slug) for slug in runtime_asset_ids([example.scene_module()])}


async def validate_example(sandbox: RenderSandbox, example: SkillExample, tokens: StyleTokens) -> ValidationReport:
    composed = compose_example(example, tokens)
    sanitized = sanitize_composition(composed.html, scene_ids=list(composed.scene_ids))
    assert sanitized.errors == ()
    return await validate_composition(
        sandbox,
        sanitized.html,
        composed.narration,
        list(Aspect),
        seed=SEED,
        runtime_assets=staged_assets(example),
    )


@pytest.mark.parametrize("example", EXAMPLES, ids=EXAMPLE_IDS)
async def test_an_example_is_valid_in_every_aspect(sandbox: RenderSandbox, example: SkillExample) -> None:
    report = await validate_example(sandbox, example, DEFAULT_STYLE_TOKENS)

    assert [(issue.code, issue.scene, issue.message) for issue in report.errors] == []
    assert report.warnings == ()


@pytest.mark.parametrize("tokens", STYLES)
@pytest.mark.parametrize("example", EXAMPLES, ids=EXAMPLE_IDS)
async def test_an_example_keeps_its_contrast_in_every_style(
    sandbox: RenderSandbox, example: SkillExample, tokens: StyleTokens
) -> None:
    report = await validate_example(sandbox, example, tokens)

    assert [(issue.code, issue.scene, issue.message) for issue in report.errors] == []
