import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, cast

from motionile.engine.ai.ports import RuntimeAssetEntry

if TYPE_CHECKING:
    from motionile.engine.render.sandbox import RuntimeAssetPayload

SERVER_ROOT: Final = Path(__file__).resolve().parents[2]
SEED_ROOT: Final = SERVER_ROOT / "seeds" / "runtime_assets"
LICENCE_FILE: Final = "licence.json"
CONTENT_TYPES: Final[Mapping[str, str]] = {
    ".json": "application/json",
    ".glb": "model/gltf-binary",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}
QUOTED_SLUG: Final = re.compile(r"""(?=(["'`])([a-z0-9]+(?:-[a-z0-9]+)*)\1)""")

type SeedKind = Literal["lottie", "gltf", "texture", "environment"]


@dataclass(frozen=True, slots=True)
class SeedAsset:
    slug: str
    kind: SeedKind
    tags: tuple[str, ...]
    description: str
    licence: str
    path: Path

    @property
    def content_type(self) -> str:
        return CONTENT_TYPES[self.path.suffix]

    def entry(self) -> RuntimeAssetEntry:
        return RuntimeAssetEntry(
            slug=self.slug, kind=self.kind, tags=self.tags, description=self.description, licence=self.licence
        )


def seed_asset(directory: Path) -> SeedAsset:
    record = cast("dict[str, object]", json.loads((directory / LICENCE_FILE).read_text(encoding="utf-8")))
    kind = str(record["kind"])
    if kind not in ("lottie", "gltf", "texture", "environment"):
        raise ValueError(f"the runtime asset seed {directory.name} has an unknown kind {kind}")
    tags = cast("list[object]", record["tags"])
    return SeedAsset(
        slug=str(record["slug"]),
        kind=kind,
        tags=tuple(str(tag) for tag in tags),
        description=str(record["description"]),
        licence=str(record["licence"]),
        path=directory / str(record["file"]),
    )


@cache
def seed_assets(root: Path = SEED_ROOT) -> tuple[SeedAsset, ...]:
    directories = sorted(path for path in root.iterdir() if (path / LICENCE_FILE).is_file())
    assets = tuple(seed_asset(directory) for directory in directories)
    return tuple(sorted(assets, key=lambda asset: (asset.kind, asset.slug)))


def seed_slugs() -> tuple[str, ...]:
    return tuple(asset.slug for asset in seed_assets())


class SeedAssetCatalog:
    async def enabled(self) -> Sequence[RuntimeAssetEntry]:
        return [asset.entry() for asset in seed_assets()]


def quoted_slugs(html: str) -> frozenset[str]:
    return frozenset(match[2] for match in QUOTED_SLUG.finditer(html))


def staged_payloads(html: str) -> dict[str, "RuntimeAssetPayload"]:
    from motionile.engine.render.sandbox import RuntimeAssetPayload  # noqa: PLC0415

    named = quoted_slugs(html)
    return {
        asset.slug: RuntimeAssetPayload(asset.kind, asset.content_type, asset.path.read_bytes())
        for asset in seed_assets()
        if asset.slug in named
    }
