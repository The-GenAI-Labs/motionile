import argparse
import asyncio
import sys
from uuid import UUID

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.modules.skills import public_summary_service_for, summarizer_for

EXIT_FAILED = 1


async def run(actor: UUID) -> int:
    resources = build_resources(get_settings(), application_name="motionile-seed-skill-summaries")
    try:
        report = await public_summary_service_for(resources).generate_missing(summarizer_for(resources), actor)
    finally:
        await resources.aclose()
    sys.stdout.write(
        f"Generated {report.generated} public summaries, rejected {report.rejected}, failed {report.failed}.\n"
    )
    return EXIT_FAILED if report.failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a public summary for every system skill version that has none; admins review them."
    )
    parser.add_argument("--actor-user-id", type=UUID, required=True, help="the admin the model usage is recorded for")
    arguments = parser.parse_args(argv)
    return asyncio.run(run(arguments.actor_user_id))


if __name__ == "__main__":
    sys.exit(main())
