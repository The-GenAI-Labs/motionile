import argparse
import asyncio
import sys
from typing import Final, TextIO

import motionile.modules.integrations  # noqa: F401 # type: ignore[reportUnusedImport]
from motionile.core.config import get_settings
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.app import create_task_app, open_for_deferring
from motionile.modules.auth import EveryoneSignOut, ReasonTooLongError

CONFIRMATION_FLAG: Final = "--confirm-sign-out-everyone"
APPLICATION_NAME: Final = "motionile-sign-out-everyone"
EXIT_FAILED: Final = 1


async def preview(resources: Resources, out: TextIO) -> int:
    live = await EveryoneSignOut(resources).live_sessions()
    print(
        f"sign-out-everyone: dry run: {live.families} session families of {live.users} users would be revoked; "
        f"run again with {CONFIRMATION_FLAG} and --reason to revoke them",
        file=out,
    )
    return 0


async def sign_out(resources: Resources, *, revoke_integrations: bool, reason: str, out: TextIO) -> int:
    async with open_for_deferring(create_task_app(resources.settings), resources.settings):
        report = await EveryoneSignOut(resources).sign_out(revoke_integrations=revoke_integrations, reason=reason)
    connections = (
        "their MCP grants and API keys are revoked by the default worker"
        if report.integrations_revoked
        else "MCP grants and API keys were kept"
    )
    print(
        f"sign-out-everyone: revoked {report.families} session families of {report.users} users; {connections}",
        file=out,
    )
    return 0


async def run(*, confirmed: bool, revoke_integrations: bool, reason: str | None, out: TextIO) -> int:
    resources = build_resources(get_settings(), application_name=APPLICATION_NAME)
    try:
        if not confirmed:
            return await preview(resources, out)
        if not reason:
            print(f"sign-out-everyone: {CONFIRMATION_FLAG} needs --reason for the audit log", file=out)
            return EXIT_FAILED
        return await sign_out(resources, revoke_integrations=revoke_integrations, reason=reason, out=out)
    finally:
        await resources.aclose()


def parser() -> argparse.ArgumentParser:
    arguments = argparse.ArgumentParser(
        description=(
            "Revoke every web session family that started before now, write the Redis deny keys and one audit_log "
            "row, and by default revoke the MCP grants and API keys of those users. Without "
            f"{CONFIRMATION_FLAG} it only counts what it would revoke."
        )
    )
    arguments.add_argument(CONFIRMATION_FLAG, dest="confirmed", action="store_true")
    arguments.add_argument("--reason", default=None)
    arguments.add_argument("--keep-integrations", action="store_true")
    return arguments


def main(argv: list[str] | None = None) -> None:
    options = parser().parse_args(argv)
    try:
        code = asyncio.run(
            run(
                confirmed=options.confirmed,
                revoke_integrations=not options.keep_integrations,
                reason=(options.reason or "").strip() or None,
                out=sys.stdout,
            )
        )
    except ReasonTooLongError as error:
        print(f"sign-out-everyone: {error}", file=sys.stderr)
        code = EXIT_FAILED
    sys.exit(code)


if __name__ == "__main__":
    main()
