from collections.abc import Sequence
from typing import Final

from motionile.engine.audio.models import WordTiming
from motionile.engine.audio.subtitles import CueSettings, build_cues
from motionile.engine.studio.document import MAX_TEXT_CHARS, MIN_CLIP_MS, Clip, round_half_up
from motionile.engine.studio.ops import MAX_CUES, CaptionCue

CAPTION_SETTINGS: Final = CueSettings(max_line_chars=42, min_duration_ms=800, max_duration_ms=5000)


def timeline_ms(clip: Clip, source_ms: int) -> int:
    return clip.start_ms + round_half_up((source_ms - clip.in_ms) / clip.speed)


def words_in_clip(clip: Clip, words: Sequence[WordTiming]) -> list[WordTiming]:
    lower = clip.in_ms
    upper = clip.source_end_ms
    return [
        WordTiming(word.text, timeline_ms(clip, word.start_ms), timeline_ms(clip, word.end_ms))
        for word in words
        if word.text.strip() and word.start_ms >= lower and word.end_ms <= upper
    ]


def caption_cues(clip: Clip, words: Sequence[WordTiming]) -> list[CaptionCue]:
    spoken = words_in_clip(clip, words)
    if not spoken:
        return []
    cues: list[CaptionCue] = []
    for cue in build_cues(spoken, settings=CAPTION_SETTINGS):
        start = max(clip.start_ms, cue.start_ms)
        end = min(clip.end_ms, cue.end_ms)
        if end - start < MIN_CLIP_MS:
            continue
        content = "\n".join(cue.lines)[:MAX_TEXT_CHARS].strip()
        if content:
            cues.append(CaptionCue(start_ms=start, duration_ms=end - start, content=content))
    return cues[:MAX_CUES]
