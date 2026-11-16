import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, cast

from pydantic import TypeAdapter, ValidationError

from motionile.engine.audio.models import WordTiming
from motionile.engine.studio.captions import caption_cues
from motionile.engine.studio.document import AssetCatalog, TimelineDocument
from motionile.engine.studio.errors import StudioErrorCode, StudioOpError
from motionile.engine.studio.ops import (
    AddCaptionsFromTranscriptOp,
    AnyOp,
    IdFactory,
    PublicOp,
    StudioOp,
    apply_one,
    assign_ids,
    locate_clip,
    settled,
)

PLACEHOLDER: Final = re.compile(r"^00000000-0000-7000-8000-[0-9a-f]{12}$")
PUBLIC_OPS: Final = TypeAdapter(list[StudioOp])

type Transcripts = Mapping[str, Sequence[WordTiming]]


@dataclass(frozen=True, slots=True)
class PreparedEdit:
    ops: tuple[PublicOp, ...]
    document: TimelineDocument


def remapped(value: object, mapping: dict[str, str], new_id: IdFactory) -> object:
    if isinstance(value, str) and PLACEHOLDER.fullmatch(value):
        if value not in mapping:
            mapping[value] = new_id()
        return mapping[value]
    if isinstance(value, list):
        return [remapped(item, mapping, new_id) for item in cast("list[object]", value)]
    if isinstance(value, dict):
        entries = cast("dict[str, object]", value)
        return {key: remapped(item, mapping, new_id) for key, item in entries.items()}
    return value


def remap_placeholders(ops: Sequence[PublicOp], new_id: IdFactory) -> list[PublicOp]:
    mapping: dict[str, str] = {}
    payload = [remapped(op.model_dump(mode="json"), mapping, new_id) for op in ops]
    try:
        return PUBLIC_OPS.validate_python(payload)
    except ValidationError as error:
        raise StudioOpError(StudioErrorCode.INVALID_DOCUMENT, "an operation is not well formed") from error


def resolved_captions(
    document: TimelineDocument, op: AddCaptionsFromTranscriptOp, transcripts: Transcripts, new_id: IdFactory
) -> AddCaptionsFromTranscriptOp:
    _, clip = locate_clip(document, op.source_clip_id)
    words = transcripts.get(clip.asset_id) if clip.asset_id is not None else None
    if words is None:
        raise StudioOpError(
            StudioErrorCode.TRANSCRIPT_UNAVAILABLE, f"there is no transcript for the audio of clip {clip.id}"
        )
    cues = [cue.model_copy(update={"clip_id": new_id()}) for cue in caption_cues(clip, words)]
    if not cues:
        raise StudioOpError(StudioErrorCode.TRANSCRIPT_UNAVAILABLE, f"no words are spoken during clip {clip.id}")
    return op.model_copy(update={"cues": cues})


def prepared_op(document: TimelineDocument, op: PublicOp, transcripts: Transcripts, new_id: IdFactory) -> PublicOp:
    ready = assign_ids(op, new_id)
    if isinstance(ready, AddCaptionsFromTranscriptOp):
        return resolved_captions(document, ready, transcripts, new_id)
    return op if ready is op else as_public(ready)


def as_public(op: AnyOp) -> PublicOp:
    return PUBLIC_OPS.validate_python([op.model_dump(mode="json")])[0]


def prepare_edit(
    document: TimelineDocument,
    ops: Sequence[PublicOp],
    assets: AssetCatalog,
    transcripts: Transcripts,
    new_id: IdFactory,
) -> PreparedEdit:
    current = document
    applied: list[PublicOp] = []
    for index, op in enumerate(remap_placeholders(ops, new_id)):
        try:
            ready = prepared_op(current, op, transcripts, new_id)
            current = settled(apply_one(current, ready, assets), assets)
        except StudioOpError as error:
            raise error.at(index) from None
        applied.append(ready)
    return PreparedEdit(tuple(applied), current)
