import hashlib
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final, Literal

from mcp_types import ElicitRequest, ElicitRequestFormParams

from motionile.mcp.context import NeedsInput, ToolContext
from motionile.mcp.errors import ToolFailed, ToolFailure
from motionile.mcp.ports import KeyValue
from motionile.mcp.principal import McpPrincipal

CONFIRM_KEY: Final = "confirm"
STATE_TTL: Final = timedelta(minutes=10)
LINK_TTL: Final = timedelta(minutes=30)
STATE_VERSION: Final = 1
TOKEN_BYTES: Final = 32
MAX_TOKEN_CHARS: Final = 128
CONFIRM_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        CONFIRM_KEY: {
            "type": "boolean",
            "title": "Confirm",
            "description": "Tick to go ahead. Nothing happens unless you confirm.",
            "default": False,
        }
    },
    "required": [CONFIRM_KEY],
}


@dataclass(frozen=True)
class Confirmed:
    pass


@dataclass(frozen=True)
class Declined:
    action: Literal["declined", "cancelled"]


type Decision = Confirmed | Declined | NeedsInput


@dataclass(frozen=True)
class PendingAction:
    tool: str
    arguments: dict[str, Any]
    principal: McpPrincipal
    title: str
    message: str
    created_at: str
    expires_at: str

    def to_json(self) -> bytes:
        return json.dumps(
            {
                "tool": self.tool,
                "arguments": self.arguments,
                "principal": self.principal.to_record(),
                "title": self.title,
                "message": self.message,
                "createdAt": self.created_at,
                "expiresAt": self.expires_at,
            },
            separators=(",", ":"),
        ).encode()

    @classmethod
    def from_json(cls, raw: bytes) -> "PendingAction":
        document: dict[str, Any] = json.loads(raw)
        return cls(
            tool=str(document["tool"]),
            arguments=dict(document["arguments"]),
            principal=McpPrincipal.from_record(dict(document["principal"])),
            title=str(document["title"]),
            message=str(document["message"]),
            created_at=str(document["createdAt"]),
            expires_at=str(document["expiresAt"]),
        )


def arguments_digest(arguments: Mapping[str, Any]) -> str:
    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def pending_key(token: str) -> str:
    return f"pending.{token_digest(token)}"


def state_key(nonce: str) -> str:
    return f"state.{nonce}"


def elicitation(message: str) -> ElicitRequest:
    return ElicitRequest(params=ElicitRequestFormParams(message=message, requested_schema=CONFIRM_SCHEMA))


def ask(ctx: ToolContext, message: str) -> NeedsInput:
    state = {
        "v": STATE_VERSION,
        "n": secrets.token_hex(16),
        "u": str(ctx.principal.user_id),
        "p": ctx.principal.key,
        "t": ctx.tool,
        "d": arguments_digest(ctx.raw_arguments),
    }
    return NeedsInput(requests={CONFIRM_KEY: elicitation(message)}, state=json.dumps(state, separators=(",", ":")))


def refused(message: str, reason: str) -> ToolFailed:
    return ToolFailed(ToolFailure(code="refused", message=message, reason=reason))


def parse_state(ctx: ToolContext, raw: str) -> str:
    try:
        state: dict[str, Any] = json.loads(raw)
    except ValueError:
        raise refused("This confirmation is not valid. Call the tool again.", "confirmation_invalid") from None
    expected = {
        "v": STATE_VERSION,
        "u": str(ctx.principal.user_id),
        "p": ctx.principal.key,
        "t": ctx.tool,
        "d": arguments_digest(ctx.raw_arguments),
    }
    nonce = state.get("n")
    if any(state.get(name) != value for name, value in expected.items()) or not isinstance(nonce, str):
        raise refused("This confirmation belongs to a different request. Call the tool again.", "confirmation_invalid")
    return nonce


async def elicited(ctx: ToolContext, message: str) -> Decision:
    if ctx.request_state is None:
        return ask(ctx, message)
    nonce = parse_state(ctx, ctx.request_state)
    answer = (ctx.responses or {}).get(CONFIRM_KEY)
    if answer is None:
        return ask(ctx, message)
    if not await ctx.runtime.store.claim(state_key(nonce), STATE_TTL):
        raise refused("This confirmation was already used. Call the tool again.", "confirmation_used")
    if answer.action == "accept":
        content = answer.content or {}
        return Confirmed() if content.get(CONFIRM_KEY) is True else Declined("declined")
    return Declined("declined" if answer.action == "decline" else "cancelled")


async def link(ctx: ToolContext, title: str, message: str) -> ToolFailed:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    now = ctx.runtime.clock.now()
    pending = PendingAction(
        tool=ctx.tool,
        arguments=dict(ctx.raw_arguments),
        principal=ctx.principal,
        title=title,
        message=message,
        created_at=now.isoformat(),
        expires_at=(now + LINK_TTL).isoformat(),
    )
    await ctx.runtime.store.put(pending_key(token), pending.to_json(), LINK_TTL)
    url = ctx.runtime.links.confirmation(token)
    return ToolFailed(
        ToolFailure(
            code="confirmation_required",
            message=(
                "Nothing has happened yet. Ask the user to open the confirmation link, sign in to Motionile and "
                f"confirm: {message}"
            ),
            next_step=url,
            details={"confirmationUrl": url, "expiresInSeconds": int(LINK_TTL.total_seconds())},
        )
    )


async def confirm(ctx: ToolContext, *, title: str, message: str) -> Decision:
    if ctx.confirmed:
        return Confirmed()
    if ctx.client.can_elicit:
        return await elicited(ctx, message)
    raise await link(ctx, title, message)


class PendingActions:
    def __init__(self, store: KeyValue) -> None:
        self._store = store

    async def peek(self, token: str, user_id: object) -> PendingAction | None:
        if not 1 <= len(token) <= MAX_TOKEN_CHARS:
            return None
        raw = await self._store.get(pending_key(token))
        if raw is None:
            return None
        pending = PendingAction.from_json(raw)
        return pending if pending.principal.user_id == user_id else None

    async def take(self, token: str, user_id: object) -> PendingAction | None:
        if await self.peek(token, user_id) is None:
            return None
        raw = await self._store.take(pending_key(token))
        if raw is None:
            return None
        pending = PendingAction.from_json(raw)
        return pending if pending.principal.user_id == user_id else None
