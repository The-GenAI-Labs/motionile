from pathlib import Path
from typing import Final

from motionile.engine.media.frames import FRAME_INDEX_EPSILON, MS_PER_SECOND, frame_index

PARITY_FIXTURE: Final = Path(__file__).resolve().parents[3] / "fixtures" / "media" / "frame-index-parity.json"
PARITY_VERSION: Final = 1
FRAME_RATES: Final = (24, 25, 30, 60)
FRAME_COUNTS: Final = (1, 7, 240)
STARTS: Final = (0.0, 500.0, 1234.5)
NUDGES: Final = (-0.0001, 0.0, 0.0001)


def time_points(start_ms: float, fps: int, frame_count: int) -> list[float]:
    points = [start_ms - 1000.0, start_ms - 0.5, start_ms]
    for frame in (0, 1, 2, frame_count - 1, frame_count, frame_count + 3, 3 * frame_count + 1):
        aligned = start_ms + frame * MS_PER_SECOND / fps
        points.extend(aligned + nudge for nudge in NUDGES)
    points.append(start_ms + 60_000.0)
    return points


def parity_cases() -> list[dict[str, object]]:
    cases: list[dict[str, object]] = []
    for fps in FRAME_RATES:
        for frame_count in FRAME_COUNTS:
            for start_ms in STARTS:
                for t_ms in time_points(start_ms, fps, frame_count):
                    for loop in (False, True):
                        cases.append(
                            {
                                "tMs": t_ms,
                                "startMs": start_ms,
                                "fps": fps,
                                "frameCount": frame_count,
                                "loop": loop,
                                "expected": frame_index(t_ms, start_ms, fps, frame_count, loop=loop),
                            }
                        )
    return cases


def parity_document() -> dict[str, object]:
    return {
        "version": PARITY_VERSION,
        "formula": "local = tMs - startMs; index = local <= 0 ? 0 : floor((local * fps) / 1000 + epsilon); "
        "loop ? index % frameCount : min(index, frameCount - 1)",
        "epsilon": FRAME_INDEX_EPSILON,
        "cases": parity_cases(),
    }
