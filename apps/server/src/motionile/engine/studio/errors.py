from enum import StrEnum


class StudioErrorCode(StrEnum):
    INVALID_DOCUMENT = "studio_invalid_document"
    DUPLICATE_ID = "studio_duplicate_id"
    LIMIT_EXCEEDED = "studio_limit_exceeded"
    TRACK_NOT_FOUND = "studio_track_not_found"
    CLIP_NOT_FOUND = "studio_clip_not_found"
    ASSET_NOT_FOUND = "studio_asset_not_found"
    TRACK_LOCKED = "studio_track_locked"
    TRACK_KIND_MISMATCH = "studio_track_kind_mismatch"
    CLIP_KIND_MISMATCH = "studio_clip_kind_mismatch"
    CLIP_OVERLAP = "studio_clip_overlap"
    SOURCE_RANGE_EXCEEDED = "studio_source_range_exceeded"
    TRIM_OUT_OF_RANGE = "studio_trim_out_of_range"
    SPLIT_OUT_OF_RANGE = "studio_split_out_of_range"
    FADE_TOO_LONG = "studio_fade_too_long"
    PROPERTY_NOT_APPLICABLE = "studio_property_not_applicable"
    TRANSITION_UNSUPPORTED = "studio_transition_unsupported"
    TRANSITION_NEEDS_NEIGHBOUR = "studio_transition_needs_neighbour"
    TRANSITION_TOO_LONG = "studio_transition_too_long"
    TRANSITION_NEEDS_HANDLE = "studio_transition_needs_handle"
    INVALID_TRACK_ORDER = "studio_invalid_track_order"
    TRANSCRIPT_UNRESOLVED = "studio_transcript_unresolved"
    TRANSCRIPT_UNAVAILABLE = "studio_transcript_unavailable"
    EMPTY_CHANGE = "studio_empty_change"


class StudioOpError(Exception):
    def __init__(self, code: StudioErrorCode, message: str, *, op_index: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.op_index = op_index

    def at(self, op_index: int) -> "StudioOpError":
        return StudioOpError(self.code, self.message, op_index=op_index)
