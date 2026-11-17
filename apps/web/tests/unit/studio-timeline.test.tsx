import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { PanelSplitter, splitterKeyTarget } from "@/features/studio/components/panel-splitter";
import { normalizeDocument } from "@/features/studio/lib/document";
import {
  addAssetEdit,
  addTextEdit,
  deleteEdit,
  firstFreeStart,
  nudgeEdit,
  splitEdit,
} from "@/features/studio/lib/edits";
import { applyBatch } from "@/features/studio/lib/ops";
import {
  fadeFactor,
  fitStage,
  mediaSeconds,
  transitionFactor,
} from "@/features/studio/lib/preview";
import { nextShuttle, shortcutFor } from "@/features/studio/lib/shortcuts";
import { formatDuration, formatTimecode, spokenDuration } from "@/features/studio/lib/timecode";
import {
  clampZoom,
  frameStep,
  MAX_PX_PER_SECOND,
  MIN_PX_PER_SECOND,
  msToPx,
  pxToMs,
  rulerTicks,
  sliderToZoom,
  snapPoints,
  snapSpan,
  snapThresholdMs,
  snapTo,
  visibleClips,
  zoomAround,
  zoomedBy,
  zoomToSlider,
} from "@/features/studio/lib/timeline-math";

import {
  asset,
  ASSET_ID,
  CLIP_ID,
  project,
  SECOND_CLIP_ID,
  VIDEO_TRACK_ID,
  videoClip,
} from "./studio-fixtures";

const document = normalizeDocument(
  project({}, [videoClip(CLIP_ID, 0, 2_000), videoClip(SECOND_CLIP_ID, 5_000, 3_000)]).document,
);
const catalog = new Map([
  [
    ASSET_ID,
    {
      id: ASSET_ID,
      kind: "video" as const,
      durationMs: 10_000,
      width: 1280,
      height: 720,
      hasAudio: true,
    },
  ],
]);
const clips = document.tracks[0]?.clips ?? [];

const key = (
  value: string,
  modifiers: Partial<Record<"shiftKey" | "altKey" | "ctrlKey" | "metaKey", boolean>> = {},
) =>
  shortcutFor({
    key: value,
    shiftKey: false,
    altKey: false,
    ctrlKey: false,
    metaKey: false,
    ...modifiers,
  });

describe("timeline pixels and time", () => {
  it("converts between pixels and milliseconds at the current zoom", () => {
    expect(msToPx(2_500, 60)).toBe(150);
    expect(pxToMs(150, 60)).toBe(2_500);
    expect(pxToMs(msToPx(1_234, 37), 37)).toBe(1_234);
  });

  it("keeps the zoom inside its range and maps the slider logarithmically", () => {
    expect(clampZoom(1)).toBe(MIN_PX_PER_SECOND);
    expect(clampZoom(10_000)).toBe(MAX_PX_PER_SECOND);
    expect(zoomedBy(60, 1)).toBeCloseTo(75);
    expect(zoomedBy(60, -1)).toBeCloseTo(48);
    expect(zoomToSlider(MIN_PX_PER_SECOND)).toBe(0);
    expect(zoomToSlider(MAX_PX_PER_SECOND)).toBe(100);
    expect(sliderToZoom(zoomToSlider(40))).toBeCloseTo(40, 0);
  });

  it("keeps the time under the pointer in place while zooming", () => {
    const scroll = zoomAround(60, 120, 300, 600);
    expect(pxToMs(scroll + 300, 120)).toBe(pxToMs(600 + 300, 60));
  });

  it("steps frames on the frame grid of the project", () => {
    expect(frameStep(0, 30, 1)).toBe(33);
    expect(frameStep(1_000, 25, -1)).toBe(960);
    expect(frameStep(10, 30, -1)).toBe(0);
  });

  it("draws ruler ticks with readable spacing", () => {
    const ticks = rulerTicks(0, 10_000, 60);
    expect(ticks[1]?.ms).toBe(2_000);
    expect(ticks.filter((tick) => tick.major).map((tick) => tick.ms)).toEqual([0, 10_000]);
  });
});

describe("timeline snapping", () => {
  const points = snapPoints(document, { playheadMs: 3_500, markers: [9_000] });

  it("collects the playhead, markers and clip edges as snap points", () => {
    expect(points).toEqual([0, 2_000, 3_500, 5_000, 8_000, 9_000]);
    expect(
      snapPoints(document, { playheadMs: 0, excludeClipIds: new Set([SECOND_CLIP_ID]) }),
    ).toEqual([0, 2_000]);
  });

  it("snaps to the nearest point inside the threshold only", () => {
    const threshold = snapThresholdMs(60);
    expect(threshold).toBe(133);
    expect(snapTo(3_450, points, threshold)).toBe(3_500);
    expect(snapTo(3_200, points, threshold)).toBe(3_200);
  });

  it("snaps a moved clip by whichever edge is closer", () => {
    expect(snapSpan(1_950, 1_000, points, 133)).toBe(2_000);
    expect(snapSpan(2_550, 1_000, points, 133)).toBe(2_500);
    expect(snapSpan(-40, 1_000, points, 133)).toBe(0);
    expect(snapSpan(6_300, 1_000, points, 133)).toBe(6_300);
  });

  it("renders only the clips inside the visible window", () => {
    expect(visibleClips(clips, 0, 1_000).map((clip) => clip.id)).toEqual([CLIP_ID]);
    expect(visibleClips(clips, 2_500, 4_000)).toEqual([]);
    expect(visibleClips(clips, 1_900, 6_000).map((clip) => clip.id)).toEqual([
      CLIP_ID,
      SECOND_CLIP_ID,
    ]);
  });
});

describe("timeline edits", () => {
  it("adds media at the first free spot of a compatible track", () => {
    const track = document.tracks[0];
    expect(track === undefined ? null : firstFreeStart(track, 1_000, 2_000)).toBe(2_000);
    const edit = addAssetEdit(document, asset({ durationMs: 2_500 }), 1_000);
    expect(edit?.ops).toMatchObject([
      { op: "add_clip", trackId: VIDEO_TRACK_ID, clip: { startMs: 2_000, durationMs: 2_500 } },
    ]);
    expect(applyBatch(document, edit?.ops ?? [], catalog).tracks[0]?.clips).toHaveLength(3);
  });

  it("adds a title on a new overlay track drawn on top", () => {
    const edit = addTextEdit(document, 500);
    const result = applyBatch(document, edit.ops, catalog);

    expect(result.tracks[0]?.kind).toBe("overlay");
    expect(result.tracks[0]?.clips[0]).toMatchObject({ kind: "text", startMs: 500 });
  });

  it("splits the clips under the playhead, deletes and nudges selections", () => {
    const split = splitEdit(document, [], 1_000);
    expect(split?.ops).toHaveLength(1);
    expect(applyBatch(document, split?.ops ?? [], catalog).tracks[0]?.clips).toHaveLength(3);
    expect(splitEdit(document, [], 3_000)).toBeNull();
    expect(deleteEdit([CLIP_ID], true)?.ops).toEqual([{ op: "ripple_delete", clipIds: [CLIP_ID] }]);
    expect(deleteEdit([], false)).toBeNull();
    const nudged = nudgeEdit(document, [CLIP_ID, SECOND_CLIP_ID], 100);
    expect(nudged?.ops.map((op) => (op.op === "move_clip" ? op.clipId : null))).toEqual([
      SECOND_CLIP_ID,
      CLIP_ID,
    ]);
    expect(
      applyBatch(document, nudged?.ops ?? [], catalog).tracks[0]?.clips.map((clip) => clip.startMs),
    ).toEqual([100, 5_100]);
  });
});

describe("preview helpers and timecodes", () => {
  const clip = {
    ...videoClip(CLIP_ID, 1_000, 2_000),
    inMs: 500,
    speed: 2,
    fadeInMs: 500,
    fadeOutMs: 500,
  };

  it("fits the canvas into the available space", () => {
    expect(fitStage({ width: 800, height: 800 }, { width: 1920, height: 1080 })).toEqual({
      width: 800,
      height: 450,
    });
    expect(fitStage({ width: 800, height: 800 }, { width: 1080, height: 1920 })).toEqual({
      width: 450,
      height: 800,
    });
  });

  it("maps timeline time to source time, fades and transitions", () => {
    expect(mediaSeconds(clip, 1_500)).toBe(1.5);
    expect(fadeFactor(clip, 1_250)).toBe(0.5);
    expect(fadeFactor(clip, 2_750)).toBe(0.5);
    expect(
      transitionFactor({ ...clip, transitionIn: { kind: "crossfade", durationMs: 1_000 } }, 1_500),
    ).toBe(0.5);
  });

  it("formats timecodes in Geist Mono friendly fixed width", () => {
    expect(formatTimecode(3_723_500, 30)).toBe("01:02:03:15");
    expect(formatDuration(65_000)).toBe("1:05");
    expect(spokenDuration(61_000)).toBe("1 minute 1 second");
  });
});

describe("editor shortcuts", () => {
  it("maps keys to editor actions", () => {
    expect(key(" ")).toBe("toggle-play");
    expect(key("k", { metaKey: true })).toBe("split");
    expect(key("K")).toBe("shuttle-stop");
    expect(key("z", { ctrlKey: true })).toBe("undo");
    expect(key("z", { ctrlKey: true, shiftKey: true })).toBe("redo");
    expect(key("Backspace", { shiftKey: true })).toBe("ripple-delete");
    expect(key("ArrowLeft", { altKey: true })).toBe("previous-clip");
    expect(key("ArrowRight", { shiftKey: true })).toBe("second-forward");
    expect(key("s")).toBe("toggle-snap");
    expect(key("?", { shiftKey: true })).toBe("help");
    expect(key("x")).toBeNull();
  });

  it("speeds up the shuttle on repeated presses and reverses direction", () => {
    expect(nextShuttle(0, 1)).toBe(1);
    expect(nextShuttle(1, 1)).toBe(2);
    expect(nextShuttle(4, 1)).toBe(4);
    expect(nextShuttle(2, -1)).toBe(-1);
    expect(nextShuttle(-1, -1)).toBe(-2);
  });
});

function SplitterHarness() {
  const [percent, setPercent] = useState(25);
  const [committed, setCommitted] = useState<number | null>(null);
  return (
    <div>
      <PanelSplitter
        percent={percent}
        controls="panel"
        onChange={setPercent}
        onCommit={setCommitted}
      />
      <output aria-label="Saved width">{committed ?? "none"}</output>
    </div>
  );
}

describe("the assistant panel splitter", () => {
  it("computes keyboard targets inside the 20 to 40 percent range", () => {
    expect(splitterKeyTarget("ArrowRight", false, 25)).toBe(26);
    expect(splitterKeyTarget("ArrowLeft", true, 25)).toBe(20);
    expect(splitterKeyTarget("ArrowLeft", true, 21)).toBe(20);
    expect(splitterKeyTarget("End", false, 25)).toBe(40);
    expect(splitterKeyTarget("Home", false, 25)).toBe(20);
    expect(splitterKeyTarget("Tab", false, 25)).toBeNull();
  });

  it("is a focusable separator that resizes with the arrow keys", async () => {
    const user = userEvent.setup();
    render(<SplitterHarness />);
    const separator = screen.getByRole("separator", { name: "Resize the assistant panel" });

    expect(separator).toHaveAttribute("aria-valuenow", "25");
    expect(separator).toHaveAttribute("aria-valuemin", "20");
    expect(separator).toHaveAttribute("aria-valuemax", "40");
    await user.tab();
    expect(separator).toHaveFocus();
    await user.keyboard("{ArrowRight}{ArrowRight}");
    expect(separator).toHaveAttribute("aria-valuenow", "27");
    await user.keyboard("{Shift>}{ArrowLeft}{/Shift}");
    expect(separator).toHaveAttribute("aria-valuenow", "22");
    await user.keyboard("{End}");
    expect(separator).toHaveAttribute("aria-valuenow", "40");
    expect(screen.getByRole("status", { name: "Saved width" })).toHaveTextContent("40");
  });
});
