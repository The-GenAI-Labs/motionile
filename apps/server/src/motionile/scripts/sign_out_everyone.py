import argparse
import asyncio
import sys
from dataclasses import dataclass
from typing import Final, TextIO

import motionile.modules.integrations  # noqa: F401 # type: ignore[reportUnusedImport]
from motionile.core.config import get_settings
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.app import create_task_app, open_for_deferring
from motionile.modules.auth import EveryoneSignOut, InvalidOperatorError, ReasonTooLongError

CONFIRMATION_FLAG: Final = "--confirm-sign-out-everyone"
APPLICATION_NAME: Final = "motionile-sign-out-everyone"
EXIT_FAILED: Final = 1


@dataclass(frozen=True, slots=True)
class Request:
    confirmed: bool
    revoke_integrations: bool
    reason: str | None
    operator: str | None


async def preview(resources: Resources, out: TextIO) -> int:
    live = await EveryoneSignOut(resources).live_sessions()
    print(
        f"sign-out-everyone: dry run: {live.families} session families of {live.users} users would be revoked; "
        f"run again with {CONFIRMATION_FLAG}, --reason and --operator to revoke them",
        file=out,
    )
    return 0


async def sign_out(resources: Resources, request: Request, reason: str, operator: str, out: TextIO) -> int:
    async with open_for_deferring(create_task_app(resources.settings), resources.settings):
        report = await EveryoneSignOut(resources).sign_out(
            revoke_integrations=request.revoke_integrations, reason=reason, operator=operator
        )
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


async def run(request: Request, out: TextIO) -> int:
    resources = build_resources(get_settings(), application_name=APPLICATION_NAME)
    try:
        if not request.confirmed:
            return await preview(resources, out)
        if not request.reason or not request.operator:
            print(f"sign-out-everyone: {CONFIRMATION_FLAG} needs --reason and --operator for the audit log", file=out)
            return EXIT_FAILED
        return await sign_out(resources, request, request.reason, request.operator, out)
    finally:
        await resources.aclose()


def parser() -> argparse.ArgumentParser:
    arguments = argparse.ArgumentParser(
        description=(
            "Revoke every web session family that started before now, write the Redis deny keys, an audit_log row "
            "when the run starts and one with the counts when it ends, and by default revoke the MCP grants and API "
            f"keys of those users. Without {CONFIRMATION_FLAG} it only counts what it would revoke."
        )
    )
    arguments.add_argument(CONFIRMATION_FLAG, dest="confirmed", action="store_true")
    arguments.add_argument("--reason", default=None)
    arguments.add_argument("--operator", default=None, help="who runs it, recorded in both audit rows")
    arguments.add_argument("--keep-integrations", action="store_true")
    return arguments


def request_from(argv: list[str] | None) -> Request:
    options = parser().parse_args(argv)
    return Request(
        confirmed=options.confirmed,
        revoke_integrations=not options.keep_integrations,
        reason=(options.reason or "").strip() or None,
        operator=(options.operator or "").strip() or None,
    )


def main(argv: list[str] | None = None) -> None:
    try:
        code = asyncio.run(run(request_from(argv), sys.stdout))
    except (ReasonTooLongError, InvalidOperatorError) as error:
        print(f"sign-out-everyone: {error}", file=sys.stderr)
        code = EXIT_FAILED
    sys.exit(code)


if __name__ == "__main__":
    main()
