import argparse
import asyncio
import sys
from pathlib import Path

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.modules.runtime_assets import (
    RuntimeAssetSeedError,
    load_seed_directory,
    runtime_asset_limits,
    runtime_asset_seeder_for,
)

DEFAULT_DIRECTORY = Path(__file__).resolve().parents[3] / "seeds" / "runtime_assets"
EXIT_FAILED = 1


async def run(directory: Path) -> int:
    resources = build_resources(get_settings(), application_name="motionile-seed-runtime-assets")
    try:
        try:
            seeds = await asyncio.to_thread(load_seed_directory, directory, runtime_asset_limits(resources))
        except RuntimeAssetSeedError as error:
            for problem in error.problems:
                sys.stderr.write(f"{problem}\n")
            return EXIT_FAILED
        report = await runtime_asset_seeder_for(resources).sync(seeds)
    finally:
        await resources.aclose()
    sys.stdout.write(
        f"Created {report.created} runtime assets, updated {report.updated}, left {report.unchanged} unchanged.\n"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Load the reviewed starter set of runtime assets (Lottie, GLB, textures and environment maps) "
        "with their licence records into storage and the runtime_assets table."
    )
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIRECTORY)
    arguments = parser.parse_args(argv)
    return asyncio.run(run(arguments.directory))


if __name__ == "__main__":
    sys.exit(main())
