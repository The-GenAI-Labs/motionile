import argparse
import asyncio
import sys
from pathlib import Path

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.modules.publishing import SpecSeedError, load_spec_directory, spec_seeder_for

DEFAULT_DIRECTORY = Path(__file__).resolve().parents[3] / "seeds" / "platform_specs"
EXIT_FAILED = 1


async def run(directory: Path) -> int:
    try:
        seeds = await asyncio.to_thread(load_spec_directory, directory)
    except SpecSeedError as error:
        for problem in error.problems:
            sys.stderr.write(f"{problem}\n")
        return EXIT_FAILED
    resources = build_resources(get_settings(), application_name="motionile-seed-platform-specs")
    try:
        report = await spec_seeder_for(resources).sync(seeds)
    finally:
        await resources.aclose()
    sys.stdout.write(
        f"Created {report.created} platform specs, updated {report.updated}, left {report.unchanged} unchanged, "
        f"skipped {report.skipped_edited} edited by an admin, created {report.flags_created} feature flags.\n"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Synchronize the reviewed platform specification files with the database and create the "
        "per-platform feature flags."
    )
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIRECTORY)
    arguments = parser.parse_args(argv)
    return asyncio.run(run(arguments.directory))


if __name__ == "__main__":
    sys.exit(main())
