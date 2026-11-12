import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.modules.brand import FontManifestError, SqlBrandFontRepository, manifest_path, parse_manifest, seed_rows


async def seed(path: Path) -> tuple[int, int]:
    source = await asyncio.to_thread(path.read_text, encoding="utf-8")
    rows = seed_rows(parse_manifest(source))
    resources = build_resources(get_settings(), application_name="motionile-seed-brand-fonts")
    inserted = 0
    try:
        async with resources.database.transaction() as session:
            repository = SqlBrandFontRepository(session)
            for row in rows:
                if await repository.upsert(row):
                    inserted += 1
    finally:
        await resources.aclose()
    return inserted, len(rows) - inserted


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the brand font library from the runtime@1.1 font manifest")
    parser.add_argument("--manifest", type=Path, default=None, help="Path to the runtime manifest.json")
    arguments = parser.parse_args(argv)
    path: Path = arguments.manifest or manifest_path()
    try:
        inserted, updated = asyncio.run(seed(path))
    except (FontManifestError, OSError) as error:
        sys.stderr.write(f"brand font seed failed: {error}\n")
        return 1
    sys.stdout.write(f"brand fonts: {inserted} inserted, {updated} updated\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
