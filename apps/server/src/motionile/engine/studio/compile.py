import asyncio
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

from motionile.engine.ffmpeg import FfmpegTools, run_ffmpeg
from motionile.engine.studio.document import (
    SOUND_CLIP_KINDS,
    TEXT_CLIP_KINDS,
    AssetCatalog,
    AssetKind,
    Clip,
    TimelineDocument,
    Track,
    TransitionKind,
)
from motionile.engine.studio.subtitles import render_track_subtitles

type ExportResolution = Literal["720p", "1080p"]

FILTER_SCRIPT_NAME: Final = "graph.txt"
SAMPLE_RATE: Final = 48_000
MIN_ATEMPO: Final = 0.5
MAX_ATEMPO: Final = 2.0
EPSILON: Final = 1e-9
RESOLUTION_SIDES: Final[Mapping[ExportResolution, int]] = {"720p": 720, "1080p": 1080}
XFADE_TRANSITIONS: Final[Mapping[TransitionKind, str]] = {
    "crossfade": "fade",
    "fade_black": "fadeblack",
    "slide_left": "slideleft",
    "zoom": "zoomin",
}
INPUT_FORMATS: Final[Mapping[AssetKind, str]] = {
    "video": "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm",
    "audio": "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav,aac,ogg,flac",
    "image": "image2,png_pipe,jpeg_pipe,webp_pipe",
}


class ExportCompileError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ExportCanvas:
    width: int
    height: int
    fps: int


@dataclass(frozen=True, slots=True)
class ExportEncoding:
    preset: str = "medium"
    crf: int = 20
    audio_bitrate: str = "192k"
    threads: int = 0


@dataclass(frozen=True, slots=True)
class CompiledExport:
    arguments: tuple[str, ...]
    filter_script: str
    subtitles: Mapping[str, str]
    duration_ms: int
    canvas: ExportCanvas


@dataclass(frozen=True, slots=True)
class Segment:
    clip: Clip
    tail_ms: int
    transition_ms: int
    transition: TransitionKind | None

    @property
    def length_ms(self) -> int:
        return self.clip.duration_ms + self.tail_ms


@dataclass
class Graph:
    lines: list[str] = field(default_factory=list[str])
    counter: int = 0

    def label(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}{self.counter}"

    def add(self, line: str) -> None:
        self.lines.append(line)

    def script(self) -> str:
        return ";\n".join(self.lines) + "\n"


def seconds(milliseconds: float) -> str:
    return f"{milliseconds / 1000:.6f}".rstrip("0").rstrip(".") or "0"


def number(value: float) -> str:
    return f"{value:.6f}".rstrip("0").rstrip(".") or "0"


def even(value: float) -> int:
    return max(2, 2 * round(value / 2))


def export_canvas(document: TimelineDocument, resolution: ExportResolution) -> ExportCanvas:
    side = RESOLUTION_SIDES[resolution]
    shorter = min(document.width, document.height)
    return ExportCanvas(
        width=even(document.width * side / shorter), height=even(document.height * side / shorter), fps=document.fps
    )


def atempo_factors(speed: float) -> list[float]:
    factors: list[float] = []
    remaining = speed
    while remaining > MAX_ATEMPO + EPSILON:
        factors.append(MAX_ATEMPO)
        remaining /= MAX_ATEMPO
    while remaining < MIN_ATEMPO - EPSILON:
        factors.append(MIN_ATEMPO)
        remaining /= MIN_ATEMPO
    if not math.isclose(remaining, 1.0):
        factors.append(remaining)
    return factors


def joins_previous(chains: Sequence[Sequence[Clip]], clip: Clip) -> bool:
    transition = clip.transition_in
    return (
        bool(chains) and transition is not None and transition.kind != "cut" and chains[-1][-1].end_ms == clip.start_ms
    )


def linked_chains(clips: Sequence[Clip]) -> list[list[Clip]]:
    chains: list[list[Clip]] = []
    for clip in clips:
        if joins_previous(chains, clip):
            chains[-1].append(clip)
        else:
            chains.append([clip])
    return chains


def transition_ms_of(clip: Clip) -> int:
    return clip.transition_in.duration_ms if clip.transition_in is not None else 0


def chain_segments(chain: Sequence[Clip]) -> list[Segment]:
    segments: list[Segment] = []
    for position, clip in enumerate(chain):
        following = chain[position + 1] if position + 1 < len(chain) else None
        joined = position > 0 and clip.transition_in is not None
        segments.append(
            Segment(
                clip=clip,
                tail_ms=transition_ms_of(following) if following is not None else 0,
                transition_ms=transition_ms_of(clip) if joined else 0,
                transition=clip.transition_in.kind if joined and clip.transition_in is not None else None,
            )
        )
    return segments


def segments_of(track: Track, include: frozenset[str]) -> list[list[Segment]]:
    return [chain_segments(chain) for chain in linked_chains([clip for clip in track.clips if clip.kind in include])]


@dataclass(frozen=True, slots=True)
class InputPlan:
    index: int
    asset_id: str
    kind: AssetKind
    path: Path
    has_audio: bool


class ExportCompiler:
    def __init__(  # noqa: PLR0913
        self,
        document: TimelineDocument,
        assets: AssetCatalog,
        sources: Mapping[str, Path],
        canvas: ExportCanvas,
        *,
        work_directory: Path,
        fonts_directory: Path | None,
    ) -> None:
        self._work = work_directory
        self._document = document
        self._assets = assets
        self._sources = sources
        self._canvas = canvas
        self._fonts = fonts_directory
        self._graph = Graph()
        self._inputs: dict[str, InputPlan] = {}
        self._video_uses: dict[str, list[str]] = {}
        self._audio_uses: dict[str, list[str]] = {}
        self._subtitles: dict[str, str] = {}

    def compile(self, output: Path, encoding: ExportEncoding) -> CompiledExport:
        duration = self._document.duration_ms
        if duration <= 0:
            raise ExportCompileError("the timeline is empty")
        self._plan_inputs()
        body = Graph()
        composite = self._composite(body, duration)
        audio = self._audio(body, duration)
        self._split_inputs()
        self._graph.lines.extend(body.lines)
        self._graph.add(f"[{composite}]format=yuv420p[vout]")
        return CompiledExport(
            arguments=self._arguments(output, encoding, audio, duration),
            filter_script=self._graph.script(),
            subtitles=dict(self._subtitles),
            duration_ms=duration,
            canvas=self._canvas,
        )

    def _plan_inputs(self) -> None:
        used = sorted({clip.asset_id for track in self._document.tracks for clip in track.clips if clip.asset_id})
        for index, asset_id in enumerate(used):
            asset = self._assets.get(asset_id)
            path = self._sources.get(asset_id)
            if asset is None or path is None:
                raise ExportCompileError(f"asset {asset_id} has no export source")
            self._inputs[asset_id] = InputPlan(index, asset_id, asset.kind, path, asset.has_audio)

    def _input_arguments(self) -> list[str]:
        arguments: list[str] = []
        for plan in sorted(self._inputs.values(), key=lambda item: item.index):
            arguments.extend(["-protocol_whitelist", "file", "-format_whitelist", INPUT_FORMATS[plan.kind]])
            if plan.kind == "image":
                arguments.extend(["-loop", "1", "-framerate", str(self._canvas.fps)])
            arguments.extend(["-i", str(plan.path)])
        return arguments

    def _use_video(self, asset_id: str) -> str:
        label = self._graph.label("sv")
        self._video_uses.setdefault(asset_id, []).append(label)
        return label

    def _use_audio(self, asset_id: str) -> str:
        label = self._graph.label("sa")
        self._audio_uses.setdefault(asset_id, []).append(label)
        return label

    def _split_inputs(self) -> None:
        for asset_id, labels in self._video_uses.items():
            index = self._inputs[asset_id].index
            outputs = "".join(f"[{label}]" for label in labels)
            self._graph.add(f"[{index}:v:0]split={len(labels)}{outputs}")
        for asset_id, labels in self._audio_uses.items():
            index = self._inputs[asset_id].index
            outputs = "".join(f"[{label}]" for label in labels)
            self._graph.add(f"[{index}:a:0]asplit={len(labels)}{outputs}")

    def _composite(self, graph: Graph, duration: int) -> str:
        canvas = self._canvas
        current = graph_label(graph, "comp")
        graph.add(
            f"color=c=black:s={canvas.width}x{canvas.height}:r={canvas.fps}:d={seconds(duration)},"
            f"format=yuv420p,setsar=1[{current}]"
        )
        for position, track in reversed(list(enumerate(self._document.tracks))):
            if track.hidden or track.kind == "audio":
                continue
            for run in segments_of(track, frozenset({"video", "image"})):
                current = self._overlay_run(graph, current, run)
            texts = [clip for clip in track.clips if clip.kind in TEXT_CLIP_KINDS]
            if texts:
                current = self._burn_text(graph, current, position, texts)
        return current

    def _overlay_run(self, graph: Graph, base: str, run: Sequence[Segment]) -> str:
        stream = self._visual_segment(graph, run[0])
        start = run[0].clip.start_ms
        for segment in run[1:]:
            following = self._visual_segment(graph, segment)
            joined = graph_label(graph, "xf")
            transition = XFADE_TRANSITIONS[segment.transition or "crossfade"]
            graph.add(
                f"[{stream}][{following}]xfade=transition={transition}:duration={seconds(segment.transition_ms)}:"
                f"offset={seconds(segment.clip.start_ms - start)}[{joined}]"
            )
            stream = joined
        delayed = graph_label(graph, "run")
        graph.add(f"[{stream}]setpts=PTS-STARTPTS+{seconds(start)}/TB[{delayed}]")
        result = graph_label(graph, "comp")
        graph.add(f"[{base}][{delayed}]overlay=x=0:y=0:eof_action=pass:format=auto[{result}]")
        return result

    def _visual_segment(self, graph: Graph, segment: Segment) -> str:
        clip = segment.clip
        canvas = self._canvas
        if clip.asset_id is None:
            raise ExportCompileError("a visual clip needs an asset")
        source = self._use_video(clip.asset_id)
        length = segment.length_ms
        steps: list[str] = []
        if clip.kind == "image":
            steps.extend([f"trim=duration={seconds(length)}", "setpts=PTS-STARTPTS"])
        else:
            end = clip.in_ms + length * clip.speed
            steps.extend(
                [
                    f"trim=start={seconds(clip.in_ms)}:end={seconds(end)}",
                    f"setpts=(PTS-STARTPTS)/{number(clip.speed)}",
                ]
            )
        transform = clip.transform
        scale = transform.scale if transform is not None else 1.0
        box_width = max(2, round(canvas.width * scale))
        box_height = max(2, round(canvas.height * scale))
        steps.extend(
            [
                f"fps={canvas.fps}",
                f"scale=w={box_width}:h={box_height}:force_original_aspect_ratio=decrease:flags=lanczos",
                "setsar=1",
            ]
        )
        filters = clip.filters
        if filters is not None and (filters.brightness, filters.contrast, filters.saturation) != (0.0, 1.0, 1.0):
            steps.append(
                f"eq=brightness={number(filters.brightness)}:contrast={number(filters.contrast)}:"
                f"saturation={number(filters.saturation)}"
            )
        steps.append("format=rgba")
        if transform is not None and not math.isclose(transform.rotation, 0.0):
            angle = number(math.radians(transform.rotation))
            steps.append(f"rotate=a={angle}:c=none:ow=rotw({angle}):oh=roth({angle})")
        if transform is not None and transform.opacity < 1.0:
            steps.append(f"colorchannelmixer=aa={number(transform.opacity)}")
        if clip.fade_in_ms:
            steps.append(f"fade=t=in:st=0:d={seconds(clip.fade_in_ms)}:alpha=1")
        if clip.fade_out_ms:
            steps.append(
                f"fade=t=out:st={seconds(clip.duration_ms - clip.fade_out_ms)}:d={seconds(clip.fade_out_ms)}:alpha=1"
            )
        prepared = graph_label(graph, "clip")
        graph.add(f"[{source}]{','.join(steps)}[{prepared}]")
        backdrop = graph_label(graph, "bg")
        graph.add(
            f"color=c=black@0.0:s={canvas.width}x{canvas.height}:r={canvas.fps}:d={seconds(length)},"
            f"format=rgba[{backdrop}]"
        )
        x = number((transform.x if transform is not None else 0.5) * canvas.width)
        y = number((transform.y if transform is not None else 0.5) * canvas.height)
        placed = graph_label(graph, "vc")
        graph.add(
            f"[{backdrop}][{prepared}]overlay=x={x}-overlay_w/2:y={y}-overlay_h/2:format=rgb:eof_action=pass,"
            f"format=gbrap,setpts=PTS-STARTPTS[{placed}]"
        )
        return placed

    def _burn_text(self, graph: Graph, base: str, position: int, clips: Sequence[Clip]) -> str:
        name = f"track-{position:02d}.ass"
        self._subtitles[name] = render_track_subtitles(clips, self._canvas.width, self._canvas.height)
        options = [f"filename={filter_path(self._work / name)}"]
        if self._fonts is not None:
            options.append(f"fontsdir={filter_path(self._fonts)}")
        result = graph_label(graph, "comp")
        graph.add(f"[{base}]ass={':'.join(options)}[{result}]")
        return result

    def _audio(self, graph: Graph, duration: int) -> str:
        streams: list[str] = []
        for track in self._document.tracks:
            if track.muted or track.kind == "caption":
                continue
            streams.extend(self._audio_run(graph, chain) for chain in self._audio_chains(track))
        output = "aout"
        total = seconds(duration)
        if not streams:
            graph.add(f"anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=duration={total}[{output}]")
            return output
        inputs = "".join(f"[{stream}]" for stream in streams)
        graph.add(
            f"{inputs}amix=inputs={len(streams)}:duration=longest:dropout_transition=0:normalize=0,"
            f"apad=whole_dur={total},atrim=duration={total},aresample={SAMPLE_RATE},"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo[{output}]"
        )
        return output

    def _sounds(self, clip: Clip) -> bool:
        if clip.asset_id is None or clip.volume <= 0.0:
            return False
        plan = self._inputs.get(clip.asset_id)
        return plan is not None and plan.has_audio

    def _audio_chains(self, track: Track) -> list[list[Segment]]:
        clips = [clip for clip in track.clips if clip.kind in SOUND_CLIP_KINDS and self._sounds(clip)]
        return [chain_segments(chain) for chain in linked_chains(clips)]

    def _audio_run(self, graph: Graph, chain: Sequence[Segment]) -> str:
        stream = self._audio_segment(graph, chain[0])
        for segment in chain[1:]:
            following = self._audio_segment(graph, segment)
            joined = graph_label(graph, "acf")
            graph.add(f"[{stream}][{following}]acrossfade=d={seconds(segment.transition_ms)}:c1=tri:c2=tri[{joined}]")
            stream = joined
        delayed = graph_label(graph, "arun")
        graph.add(f"[{stream}]adelay=delays={chain[0].clip.start_ms}:all=1[{delayed}]")
        return delayed

    def _audio_segment(self, graph: Graph, segment: Segment) -> str:
        clip = segment.clip
        if clip.asset_id is None:
            raise ExportCompileError("a sound clip needs an asset")
        length = segment.length_ms
        source = self._use_audio(clip.asset_id)
        steps = [
            f"atrim=start={seconds(clip.in_ms)}:end={seconds(clip.in_ms + length * clip.speed)}",
            "asetpts=PTS-STARTPTS",
            f"aresample={SAMPLE_RATE}",
            "aformat=sample_fmts=fltp:channel_layouts=stereo",
            *(f"atempo={number(factor)}" for factor in atempo_factors(clip.speed)),
            f"volume={number(clip.volume)}",
        ]
        if clip.fade_in_ms:
            steps.append(f"afade=t=in:st=0:d={seconds(clip.fade_in_ms)}")
        if clip.fade_out_ms:
            steps.append(f"afade=t=out:st={seconds(clip.duration_ms - clip.fade_out_ms)}:d={seconds(clip.fade_out_ms)}")
        steps.extend([f"apad=whole_dur={seconds(length)}", f"atrim=duration={seconds(length)}"])
        label = graph_label(graph, "ac")
        graph.add(f"[{source}]{','.join(steps)}[{label}]")
        return label

    def _arguments(self, output: Path, encoding: ExportEncoding, audio: str, duration: int) -> tuple[str, ...]:
        return (
            "-y",
            *self._input_arguments(),
            "-filter_complex_script",
            str(self._work / FILTER_SCRIPT_NAME),
            "-map",
            "[vout]",
            "-map",
            f"[{audio}]",
            "-c:v",
            "libx264",
            "-preset",
            encoding.preset,
            "-crf",
            str(encoding.crf),
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(self._canvas.fps),
            "-g",
            str(self._canvas.fps * 2),
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_range",
            "tv",
            "-threads",
            str(encoding.threads),
            "-c:a",
            "aac",
            "-b:a",
            encoding.audio_bitrate,
            "-ar",
            str(SAMPLE_RATE),
            "-t",
            seconds(duration),
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(output),
        )


def graph_label(graph: Graph, prefix: str) -> str:
    return graph.label(prefix)


def filter_path(path: Path) -> str:
    text = path.as_posix().replace("\\", "/").replace("'", "\\'").replace(":", "\\:")
    return f"'{text}'"


def compile_export(  # noqa: PLR0913
    document: TimelineDocument,
    assets: AssetCatalog,
    sources: Mapping[str, Path],
    canvas: ExportCanvas,
    output: Path,
    *,
    work_directory: Path,
    fonts_directory: Path | None = None,
    encoding: ExportEncoding | None = None,
) -> CompiledExport:
    compiler = ExportCompiler(
        document, assets, sources, canvas, work_directory=work_directory, fonts_directory=fonts_directory
    )
    return compiler.compile(output, encoding or ExportEncoding())


def write_plan(compiled: CompiledExport, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / FILTER_SCRIPT_NAME).write_text(compiled.filter_script, encoding="utf-8")
    for name, content in compiled.subtitles.items():
        (directory / name).write_text(content, encoding="utf-8")


async def run_export(tools: FfmpegTools, compiled: CompiledExport, directory: Path, *, timeout_seconds: float) -> None:
    await asyncio.to_thread(write_plan, compiled, directory)
    await run_ffmpeg(tools, compiled.arguments, timeout_seconds=timeout_seconds)
