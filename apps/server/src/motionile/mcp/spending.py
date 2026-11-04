import hashlib
from collections.abc import Awaitable, Callable
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.mcp.confirmations import arguments_digest
from motionile.mcp.context import ToolContext
from motionile.mcp.errors import ToolFailed, ToolFailure
from motionile.mcp.models.common import ToolOutput
from motionile.mcp.ports import ReservationHook, StoredResult

SCOPE_PREFIX: Final = "mcp."


def replay_scope(tool: str) -> str:
    return f"{SCOPE_PREFIX}{tool}"


def fingerprint(ctx: ToolContext) -> bytes:
    return hashlib.sha256(f"{ctx.tool}\n{arguments_digest(ctx.raw_arguments)}".encode()).digest()


async def guard_spend(ctx: ToolContext, *, estimate: int, max_credits: int) -> int | None:
    if estimate > max_credits:
        raise ToolFailed(
            ToolFailure(
                code="limit_exceeded",
                message=(
                    f"This costs {estimate} credits, more than maxCredits {max_credits}. Nothing was reserved. "
                    "Ask the user before raising maxCredits."
                ),
                reason="max_credits_exceeded",
                details={"estimate": estimate, "maxCredits": max_credits},
            )
        )
    remaining = await ctx.runtime.spend.remaining(ctx.principal)
    if remaining is not None and estimate > remaining:
        raise ToolFailed(
            ToolFailure(
                code="limit_exceeded",
                message=(
                    f"This costs {estimate} credits but this connection may spend only {remaining} more today. "
                    "Nothing was reserved. The user can raise the daily limit in Motionile."
                ),
                next_step=ctx.runtime.links.integrations,
                reason="daily_limit_exceeded",
                details={"estimate": estimate, "remaining": remaining},
            )
        )
    return remaining


def reservation_hook(ctx: ToolContext, *, reference_type: str) -> ReservationHook:
    async def reserve(session: AsyncSession, reference_id: UUID, amount: int) -> None:
        await ctx.runtime.spend.reserve(
            session,
            ctx.principal,
            tool=ctx.tool,
            reference_type=reference_type,
            reference_id=reference_id,
            amount=amount,
        )

    return reserve


async def replayed[OutputT: ToolOutput](ctx: ToolContext, key: str, model: type[OutputT]) -> OutputT | None:
    stored = await ctx.runtime.replays.lookup(ctx.principal.user_id, replay_scope(ctx.tool), key, fingerprint(ctx))
    return model.model_validate(stored.body) if stored is not None else None


async def run_once[OutputT: ToolOutput](
    ctx: ToolContext, key: str, model: type[OutputT], operation: Callable[[], Awaitable[OutputT]]
) -> OutputT:
    replays = ctx.runtime.replays
    claim = await replays.claim(ctx.principal.user_id, replay_scope(ctx.tool), key, fingerprint(ctx))
    if isinstance(claim, StoredResult):
        return model.model_validate(claim.body)
    try:
        output = await operation()
    except BaseException:
        await replays.release(claim)
        raise
    await replays.complete(claim, output.model_dump(mode="json", by_alias=True))
    return output
