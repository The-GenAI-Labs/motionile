import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import httpx
import orjson
from pydantic import BaseModel

from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, SafeHttpClient
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmError, LlmResult, LlmUsage
from motionile.engine.ai.ports import ActivePrompt
from motionile.engine.ai.storyboard_v3 import MediaRequest, MediaRole, MediaSelection
from motionile.engine.media.frames import ClipExtraction, FrameSequence, FrameSequenceError
from motionile.engine.media.images.fake import fake_image_bytes
from motionile.engine.media.ports import LikenessRequest, MediaItem, StoredMedia
from motionile.engine.media.types import LikenessVerdict, SceneAssetRef
from motionile.engine.safety.types import (
    UNAVAILABLE_REASON,
    Decision,
    ImageSubject,
    SafetyVerdict,
    TextSubject,
)

USER_ID = UUID("0199eb00-0000-7000-8000-00000000a001")
JOB_ID = UUID("0199eb00-0000-7000-8000-00000000b001")


async def public_dns(_host: str, _port: int) -> list[IPAddress]:
    return [ipaddress.ip_address("104.18.0.1")]


@dataclass
class Script:
    responses: list[httpx.Response | Exception]
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def json_response(payload: object, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, content=orjson.dumps(payload), headers=headers)


def safe_client(script: Script) -> SafeHttpClient:
    return SafeHttpClient(OutboundHttpSettings(), resolver=public_dns, transport=httpx.MockTransport(script))


@dataclass
class Sleeps:
    delays: list[float] = field(default_factory=list[float])

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def call_context(call_key: str = "job:media") -> CallContext:
    return CallContext(user_id=USER_ID, job_id=JOB_ID, stage="media", call_key=call_key)


@dataclass
class RecordingLedger:
    records: list[tuple[CallContext, LlmUsage]] = field(default_factory=list[tuple[CallContext, LlmUsage]])

    async def record(self, context: CallContext, usage: LlmUsage) -> None:
        self.records.append((context, usage))


def media_request(  # noqa: PLR0913
    *,
    role: MediaRole = "illustration",
    description: str = "a calm forest at dawn with mist between tall pine trees",
    aspects: Sequence[AspectName] = ("16:9",),
    mood: str | None = "calm",
    selection: MediaSelection | None = None,
    request_id: str = "m1",
) -> MediaRequest:
    return MediaRequest(
        id=request_id,
        role=role,
        description=description,
        mood=mood,
        aspects=list(aspects),
        alt_text="A misty pine forest at dawn",
        selection=selection or MediaSelection(),
    )


def verdict(decision: Decision, reason: str | None = None) -> SafetyVerdict:
    return SafetyVerdict(decision=decision, reason_code=reason, policy_code=None)


ALLOW = verdict(Decision.ALLOW)
UNAVAILABLE = verdict(Decision.BLOCK, UNAVAILABLE_REASON)


@dataclass
class ScriptedSafety:
    text_verdict: SafetyVerdict = ALLOW
    image_verdict: SafetyVerdict = ALLOW
    blocked_images: frozenset[bytes] = frozenset()
    texts: list[TextSubject] = field(default_factory=list[TextSubject])
    images: list[ImageSubject] = field(default_factory=list[ImageSubject])

    async def check_text(self, subject: TextSubject) -> SafetyVerdict:
        self.texts.append(subject)
        return self.text_verdict

    async def check_image(self, subject: ImageSubject, data: bytes, media_type: str) -> SafetyVerdict:
        del media_type
        self.images.append(subject)
        if data in self.blocked_images:
            return verdict(Decision.BLOCK, "moderation_sexual")
        return self.image_verdict


@dataclass
class ScriptedLikeness:
    verdict: LikenessVerdict = field(default_factory=lambda: LikenessVerdict(allowed=True))
    error: Exception | None = None
    texts: list[str] = field(default_factory=list[str])

    async def check(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict:
        del context
        self.texts.append(request.text)
        if self.error is not None:
            raise self.error
        return self.verdict


@dataclass
class CountingAllowance:
    remaining: int = 10
    taken: int = 0

    async def take(self, user_id: UUID, job_id: UUID | None) -> bool:
        del user_id, job_id
        if self.remaining <= 0:
            return False
        self.remaining -= 1
        self.taken += 1
        return True


@dataclass
class MemoryStore:
    items: list[MediaItem] = field(default_factory=list[MediaItem])
    uploads: dict[UUID, StoredMedia] = field(default_factory=dict[UUID, StoredMedia])

    async def save(self, item: MediaItem) -> SceneAssetRef:
        self.items.append(item)
        variants: dict[AspectName, UUID] = {aspect: uuid4() for aspect in item.stills}
        if item.is_sequence:
            first = next(iter(item.sequences.values()))
            return SceneAssetRef(
                asset_id=uuid4(),
                kind="sequence",
                role=item.role,
                alt_text=item.alt_text,
                variants=variants,
                fps=first.fps,
                frame_count=first.frame_count,
                duration_ms=first.duration_ms,
            )
        return SceneAssetRef(asset_id=uuid4(), kind="image", role=item.role, alt_text=item.alt_text, variants=variants)

    async def existing(self, user_id: UUID, asset_id: UUID) -> StoredMedia | None:
        return self.uploads.get(asset_id) if user_id == USER_ID else None


def webp_frame(seed: str) -> bytes:
    return fake_image_bytes(seed, "16:9")


@dataclass
class FakeClipExtractor:
    frames: int = 12
    fail: bool = False
    extractions: list[ClipExtraction] = field(default_factory=list[ClipExtraction])

    async def extract(self, clip: bytes, extraction: ClipExtraction) -> FrameSequence:
        self.extractions.append(extraction)
        if self.fail:
            raise FrameSequenceError("fake extraction failed")
        count = min(self.frames, extraction.max_frames)
        frames = tuple(webp_frame(f"{len(clip)}:{index}") for index in range(count))
        return FrameSequence(frames=frames, fps=extraction.fps, width=extraction.width, height=extraction.height)


@dataclass
class StaticPrompts:
    body: str = "You check scene media. {{ canary }}"

    async def active(self, key: str) -> ActivePrompt:
        return ActivePrompt(
            key=key, version_id=uuid4(), version=1, body=self.body, canary="canary-0001", variables=("canary",)
        )

    async def all_active(self) -> list[ActivePrompt]:
        return [await self.active("media.screen")]


@dataclass
class ScriptedLlm:
    replies: list[BaseModel | LlmError]
    calls: list[LlmCall] = field(default_factory=list[LlmCall])

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        self.calls.append(call)
        reply = self.replies.pop(0)
        if isinstance(reply, LlmError):
            raise reply
        parsed = output.model_validate(reply.model_dump())
        usage = LlmUsage(
            provider="fake", model="fake", input_tokens=1, output_tokens=1, cached_input_tokens=0, cost_micros_usd=0
        )
        return LlmResult(output=parsed, usage=usage, attempts=1, fallback_used=False)
