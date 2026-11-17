import json
import re
from collections.abc import Sequence
from typing import Final, cast

from motionile.engine.ai.llm.models import LlmCall
from motionile.engine.ai.prompts.delimit import block_body

SILENCE_MS: Final = 700
PADDING_MS: Final = 150
MIN_PIECE_MS: Final = 50
TITLE_MS: Final = 3000
MIN_TITLE_MS: Final = 1000
FIRST_PLACEHOLDER: Final = "00000000-0000-7000-8000-000000000001"
MISSING_CLIP: Final = "00000000-0000-7000-8000-0000000000fe"
INVALID_ONCE_MARKER: Final = "mo-fake-studio:invalid-once"
INVALID_MARKER: Final = "mo-fake-studio:invalid"
TITLE_PATTERN: Final = re.compile(r"add (?:a )?title[:\s]+(?P<text>.+)", re.IGNORECASE | re.DOTALL)
ASPECT_PATTERNS: Final[Sequence[tuple[re.Pattern[str], str]]] = (
    (re.compile(r"\b9\s*:\s*16\b|\bvertical\b|\bportrait\b", re.IGNORECASE), "9:16"),
    (re.compile(r"\b16\s*:\s*9\b|\blandscape\b|\bwidescreen\b", re.IGNORECASE), "16:9"),
    (re.compile(r"\b1\s*:\s*1\b|\bsquare\b", re.IGNORECASE), "1:1"),
)
HELP_REPLY: Final = "I can add captions, cut silences, change the aspect ratio or add a title."

type Json = dict[str, object]


def block(call: LlmCall, tag: str) -> str | None:
    for item in call.user_blocks:
        if isinstance(item, str):
            body = block_body(item, tag)
            if body is not None:
                return body
    return None


def parsed(text: str | None) -> Json:
    if text is None:
        return {}
    try:
        value: object = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return cast("Json", value) if isinstance(value, dict) else {}


def items(value: object) -> list[Json]:
    if not isinstance(value, list):
        return []
    return [cast("Json", item) for item in cast("list[object]", value) if isinstance(item, dict)]


def integer(value: object, default: int = 0) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def number(value: object, default: float = 1.0) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else default


def answer(reply: str, ops: Sequence[Json], summary: str = "") -> str:
    return json.dumps({"reply": reply, "summary": summary, "ops": list(ops)}, separators=(",", ":"))


class StudioScene:
    def __init__(self, document: Json, transcripts: Json) -> None:
        self.project = cast("Json", document.get("project")) if isinstance(document.get("project"), dict) else {}
        self.tracks = items(document.get("tracks"))
        self.assets = {str(asset.get("id")): asset for asset in items(document.get("assets"))}
        self.words: dict[str, list[tuple[int, int]]] = {}
        for entry in items(transcripts.get("assets")):
            spans: list[tuple[int, int]] = []
            for word in cast("list[object]", entry.get("words") or []):
                if isinstance(word, list) and len(cast("list[object]", word)) >= 2:  # noqa: PLR2004
                    pair = cast("list[object]", word)
                    spans.append((integer(pair[0]), integer(pair[1])))
            self.words[str(entry.get("assetId"))] = spans

    def sound_clips(self) -> list[tuple[Json, Json]]:
        found: list[tuple[Json, Json]] = []
        for track in self.tracks:
            found.extend((track, clip) for clip in items(track.get("clips")) if clip.get("kind") in {"video", "audio"})
        return found

    def transcribed(self) -> tuple[Json, Json] | None:
        for track, clip in self.sound_clips():
            if str(clip.get("assetId")) in self.words:
                return track, clip
        return None


def captions(scene: StudioScene) -> str:
    target = scene.transcribed() or next(iter(scene.sound_clips()), None)
    if target is None:
        return answer("There is no clip with speech to caption yet.", [])
    _, clip = target
    op: Json = {"op": "add_captions_from_transcript", "sourceClipId": clip.get("id")}
    return answer("I added captions from the transcript.", [op], "Added captions")


def speech_segments(spans: Sequence[tuple[int, int]], lower: int, upper: int) -> list[tuple[int, int]]:
    inside = sorted((start, end) for start, end in spans if start >= lower and end <= upper)
    segments: list[tuple[int, int]] = []
    for start, end in inside:
        if segments and start - segments[-1][1] <= SILENCE_MS:
            segments[-1] = (segments[-1][0], end)
        else:
            segments.append((start, end))
    return [(max(lower, start - PADDING_MS), min(upper, end + PADDING_MS)) for start, end in segments]


def piece(clip: Json, start: int, source: tuple[int, int], speed: float) -> Json:
    entry: Json = {
        "assetId": clip.get("assetId"),
        "kind": clip.get("kind"),
        "startMs": start,
        "durationMs": round((source[1] - source[0]) / speed),
        "inMs": source[0],
        "speed": speed,
        "volume": number(clip.get("volume")),
    }
    return {"op": "add_clip", "trackId": "", "clip": entry}


def silences(scene: StudioScene) -> str:
    target = scene.transcribed()
    if target is None:
        return answer("Cutting silences needs a transcript of the speech, and none is ready yet.", [])
    track, clip = target
    speed = number(clip.get("speed"))
    start = integer(clip.get("startMs"))
    duration = integer(clip.get("durationMs"))
    lower = integer(clip.get("inMs"))
    upper = lower + round(duration * speed)
    segments = speech_segments(scene.words[str(clip.get("assetId"))], lower, upper)
    if not segments or (len(segments) == 1 and segments[0] == (lower, upper)):
        return answer("I found no long silences to cut.", [])
    ops: list[Json] = [{"op": "delete_clips", "clipIds": [clip.get("id")]}]
    cursor = start
    for segment in segments:
        added = piece(clip, cursor, segment, speed)
        added["trackId"] = track.get("id")
        length = integer(cast("Json", added["clip"]).get("durationMs"))
        if length < MIN_PIECE_MS:
            continue
        ops.append(added)
        cursor += length
    removed = start + duration - cursor
    for later in items(track.get("clips")):
        if integer(later.get("startMs")) >= start + duration and removed > 0:
            ops.append(
                {"op": "move_clip", "clipId": later.get("id"), "startMs": integer(later.get("startMs")) - removed}
            )
    return answer(f"I cut {removed} ms of silence.", ops, "Cut silences")


def aspect(scene: StudioScene, value: str) -> str:
    del scene
    return answer(
        f"The project is now {value}.", [{"op": "set_project", "aspect": value}], f"Changed aspect to {value}"
    )


def title(scene: StudioScene, text: str) -> str:
    content = text.strip().strip("\"'").strip()[:200] or "Title"
    duration = integer(scene.project.get("durationMs"))
    length = max(MIN_TITLE_MS, min(TITLE_MS, duration or TITLE_MS))
    ops: list[Json] = [
        {"op": "add_track", "track": {"id": FIRST_PLACEHOLDER, "kind": "overlay", "name": "Title"}, "index": 0},
        {
            "op": "add_clip",
            "trackId": FIRST_PLACEHOLDER,
            "clip": {
                "kind": "text",
                "startMs": 0,
                "durationMs": length,
                "fadeInMs": 200,
                "fadeOutMs": 200,
                "text": {"content": content, "font": "display", "size": 96, "weight": 700},
                "transform": {"x": 0.5, "y": 0.2},
            },
        },
    ]
    return answer("I added the title at the start.", ops, "Added a title")


def invalid() -> str:
    return answer("Trying an edit.", [{"op": "delete_clips", "clipIds": [MISSING_CLIP]}], "Broken edit")


def studio_response(call: LlmCall) -> str:  # noqa: PLR0911
    message = block(call, "user_query") or ""
    scene = StudioScene(parsed(block(call, "studio_document")), parsed(block(call, "transcript")))
    lowered = message.lower()
    if INVALID_ONCE_MARKER in lowered:
        if block(call, "issues") is None:
            return invalid()
    elif INVALID_MARKER in lowered:
        return invalid()
    title_match = TITLE_PATTERN.search(message)
    if title_match is not None:
        return title(scene, title_match["text"])
    if "caption" in lowered or "subtitle" in lowered:
        return captions(scene)
    if "silence" in lowered or "pause" in lowered:
        return silences(scene)
    for pattern, value in ASPECT_PATTERNS:
        if pattern.search(message) is not None:
            return aspect(scene, value)
    return answer(HELP_REPLY, [])
