import json
from collections.abc import Mapping, Sequence
from typing import Final

from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.studio.models import MAX_TRANSCRIPT_WORDS, AgentAsset, AgentOutput
from motionile.engine.audio.models import WordTiming
from motionile.engine.studio import PUBLIC_OP_NAMES, Clip, TimelineDocument

COMPACT: Final = (",", ":")


def compact_clip(clip: Clip) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": clip.id,
        "kind": clip.kind,
        "startMs": clip.start_ms,
        "durationMs": clip.duration_ms,
    }
    if clip.asset_id is not None:
        entry |= {"assetId": clip.asset_id, "inMs": clip.in_ms, "speed": clip.speed, "volume": clip.volume}
    if clip.text is not None:
        entry["text"] = clip.text.content
    if clip.transition_in is not None:
        entry["transitionIn"] = clip.transition_in.kind
    return entry


def compact_document(document: TimelineDocument, assets: Sequence[AgentAsset]) -> str:
    payload = {
        "project": {
            "name": document.name,
            "aspect": document.aspect,
            "fps": document.fps,
            "durationMs": document.duration_ms,
        },
        "tracks": [
            {
                "id": track.id,
                "kind": track.kind,
                "name": track.name,
                "muted": track.muted,
                "locked": track.locked,
                "hidden": track.hidden,
                "clips": [compact_clip(clip) for clip in track.clips],
            }
            for track in document.tracks
        ],
        "assets": [
            {
                "id": asset.id,
                "kind": asset.kind,
                "source": asset.source,
                "durationMs": asset.duration_ms,
                "hasAudio": asset.has_audio,
                "transcript": asset.transcript,
            }
            for asset in assets
        ],
    }
    return json.dumps(payload, separators=COMPACT, ensure_ascii=False)


def compact_transcripts(transcripts: Mapping[str, Sequence[WordTiming]]) -> str | None:
    remaining = MAX_TRANSCRIPT_WORDS
    entries: list[dict[str, object]] = []
    for asset_id in sorted(transcripts):
        words = list(transcripts[asset_id])[: max(remaining, 0)]
        remaining -= len(words)
        entries.append({"assetId": asset_id, "words": [[word.start_ms, word.end_ms, word.text] for word in words]})
    if not entries:
        return None
    return json.dumps({"assets": entries}, separators=COMPACT, ensure_ascii=False)


def context_lines(document: TimelineDocument) -> list[str]:
    return [
        "task: studio_edit",
        f"timelineSchema: {document.schema_}",
        f"operations: {', '.join(PUBLIC_OP_NAMES)}",
        "placeholderIds: 00000000-0000-7000-8000-000000000001 to 00000000-0000-7000-8000-0000000000ff",
        "trackOrder: the first track is drawn on top",
        "units: milliseconds",
    ]


def agent_blocks(  # noqa: PLR0913
    document: TimelineDocument,
    assets: Sequence[AgentAsset],
    transcripts: Mapping[str, Sequence[WordTiming]],
    message: str,
    boundary: DataBoundary,
    *,
    previous: AgentOutput | None = None,
    issues: Sequence[str] = (),
) -> list[str]:
    blocks = [
        delimit("context", "\n".join(context_lines(document)), boundary=boundary),
        delimit("studio_document", compact_document(document, assets), boundary=boundary),
    ]
    transcript = compact_transcripts(transcripts)
    if transcript is not None:
        blocks.append(delimit("transcript", transcript, boundary=boundary))
    blocks.append(delimit("user_query", message, boundary=boundary))
    if previous is not None and issues:
        blocks.append(delimit("previous_attempt", previous.model_dump_json(by_alias=True), boundary=boundary))
        blocks.append(delimit("issues", "\n".join(issues), boundary=boundary))
    return blocks
