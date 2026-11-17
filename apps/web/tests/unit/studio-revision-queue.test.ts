import { describe, expect, it, vi } from "vitest";

import { normalizeDocument } from "@/features/studio/lib/document";
import {
  assignedIds,
  isPlaceholderId,
  newPlaceholderId,
  remapIds,
} from "@/features/studio/lib/ids";
import type { PublicOp } from "@/features/studio/lib/ops";
import {
  MAX_OPS_PER_REVISION,
  type QueueNotice,
  RevisionQueue,
  takeBatch,
} from "@/features/studio/lib/revision-queue";
import type { RevisionResult, StudioProject } from "@/features/studio/types/studio.types";
import { ApiError } from "@/lib/api/api-error";

import {
  ASSET_ID,
  CLIP_ID,
  project,
  revisionResult,
  SECOND_CLIP_ID,
  VIDEO_TRACK_ID,
  videoClip,
} from "./studio-fixtures";

const PLACEHOLDER = "00000000-0000-7000-8000-00000000abcd";
const SERVER_ID = "018f0000-0000-7000-8000-0000000000f1";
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

const addClip = (id: string, startMs: number, durationMs = 2_000): PublicOp => ({
  op: "add_clip",
  trackId: VIDEO_TRACK_ID,
  clip: { id, assetId: ASSET_ID, kind: "video", startMs, durationMs },
});

const problem = (status: number, code: string) =>
  new ApiError({ kind: "http", status, code, title: code, detail: `${code} detail` });

const deferred = <Value>() => {
  let resolve: (value: Value) => void = () => undefined;
  let reject: (error: unknown) => void = () => undefined;
  const promise = new Promise<Value>((onResolve, onReject) => {
    resolve = onResolve;
    reject = onReject;
  });
  return { promise, resolve, reject };
};

const withClips = (version: number, clips: ReturnType<typeof videoClip>[]): StudioProject =>
  project({ version, updatedAt: `2026-11-17T10:00:0${version.toString()}Z` }, clips);

const setup = (start: StudioProject = withClips(1, [])) => {
  const send =
    vi.fn<(baseVersion: number, ops: PublicOp[], summary: string) => Promise<RevisionResult>>();
  const reload = vi.fn<() => Promise<StudioProject>>();
  const notices: QueueNotice[] = [];
  const confirmed: StudioProject[] = [];
  const assigned: ReadonlyMap<string, string>[] = [];
  const queue = new RevisionQueue(
    start,
    { send, reload },
    {
      assets: catalog,
      debounceMs: 0,
      onNotice: (notice) => notices.push(notice),
      onConfirmed: (value) => confirmed.push(value),
      onIdsAssigned: (mapping) => assigned.push(mapping),
    },
  );
  return { queue, send, reload, notices, confirmed, assigned };
};

describe("Studio placeholder ids", () => {
  it("creates placeholders the server recognises and maps them to the ids it assigned", () => {
    const placeholder = newPlaceholderId();
    expect(isPlaceholderId(placeholder)).toBe(true);
    expect(isPlaceholderId(CLIP_ID)).toBe(false);

    const mapping = assignedIds([addClip(PLACEHOLDER, 0)], [addClip(SERVER_ID, 0)]);

    expect([...mapping]).toEqual([[PLACEHOLDER, SERVER_ID]]);
    expect(remapIds({ op: "delete_clips", clipIds: [PLACEHOLDER] }, mapping)).toEqual({
      op: "delete_clips",
      clipIds: [SERVER_ID],
    });
  });

  it("splits a long run of edits into revisions of at most 200 operations", () => {
    const edits = [
      { ops: Array.from({ length: 150 }, () => addClip(PLACEHOLDER, 0)), summary: "a" },
      { ops: Array.from({ length: 100 }, () => addClip(PLACEHOLDER, 0)), summary: "b" },
    ];

    const [batch, rest] = takeBatch(edits);

    expect(batch.flatMap((edit) => edit.ops).length).toBeLessThanOrEqual(MAX_OPS_PER_REVISION);
    expect(rest).toHaveLength(1);
  });
});

describe("the Studio revision queue", () => {
  it("applies an edit at once, batches it into one revision and adopts the server ids", async () => {
    const { queue, send, assigned, confirmed } = setup();
    send.mockResolvedValueOnce(
      revisionResult(withClips(2, [videoClip(SERVER_ID, 0, 2_000)]), [addClip(SERVER_ID, 0)]),
    );

    expect(queue.edit([addClip(PLACEHOLDER, 0)], "Added a clip")).toBe(true);
    expect(queue.getSnapshot().document.tracks[0]?.clips.map((clip) => clip.id)).toEqual([
      PLACEHOLDER,
    ]);
    expect(queue.getSnapshot().status).toBe("pending");

    await queue.flush();

    expect(send).toHaveBeenCalledWith(1, [addClip(PLACEHOLDER, 0)], "Added a clip");
    expect(assigned).toEqual([new Map([[PLACEHOLDER, SERVER_ID]])]);
    expect(confirmed.map((item) => item.version)).toEqual([2]);
    expect(queue.getSnapshot()).toMatchObject({ version: 2, status: "idle" });
    expect(queue.getSnapshot().document.tracks[0]?.clips.map((clip) => clip.id)).toEqual([
      SERVER_ID,
    ]);
  });

  it("rewrites edits made while a revision was saving to the ids the server assigned", async () => {
    const { queue, send } = setup();
    const first = deferred<RevisionResult>();
    send.mockReturnValueOnce(first.promise);
    send.mockResolvedValueOnce(revisionResult(withClips(3, []), []));

    queue.edit([addClip(PLACEHOLDER, 0)], "Added a clip");
    const idle = queue.flush();
    queue.edit([{ op: "delete_clips", clipIds: [PLACEHOLDER] }], "Deleted a clip");
    first.resolve(
      revisionResult(withClips(2, [videoClip(SERVER_ID, 0, 2_000)]), [addClip(SERVER_ID, 0)]),
    );
    await idle;
    await queue.flush();

    expect(send).toHaveBeenLastCalledWith(
      2,
      [{ op: "delete_clips", clipIds: [SERVER_ID] }],
      "Deleted a clip",
    );
    expect(queue.getSnapshot().version).toBe(3);
  });

  it("replays pending edits on the newer version after a version conflict", async () => {
    const { queue, send, reload, notices } = setup();
    const fresh = withClips(4, [videoClip(SECOND_CLIP_ID, 6_000, 2_000)]);
    send.mockRejectedValueOnce(problem(409, "studio_version_conflict"));
    send.mockResolvedValueOnce(
      revisionResult(
        withClips(5, [videoClip(CLIP_ID, 0, 2_000), videoClip(SECOND_CLIP_ID, 6_000, 2_000)]),
        [addClip(CLIP_ID, 0)],
      ),
    );
    reload.mockResolvedValueOnce(fresh);

    queue.edit([addClip(CLIP_ID, 0)], "Added a clip");
    await queue.flush();
    await vi.waitFor(() => {
      expect(send).toHaveBeenCalledTimes(2);
    });
    await queue.flush();

    expect(send.mock.calls[1]?.[0]).toBe(4);
    expect(notices).toEqual([{ kind: "replayed" }]);
    expect(queue.getSnapshot().version).toBe(5);
    expect(queue.getSnapshot().document.tracks[0]?.clips.map((clip) => clip.id)).toEqual([
      CLIP_ID,
      SECOND_CLIP_ID,
    ]);
  });

  it("discards pending edits that no longer fit the newer version", async () => {
    const { queue, send, reload, notices } = setup();
    const fresh = withClips(4, [videoClip(SECOND_CLIP_ID, 0, 3_000)]);
    send.mockRejectedValueOnce(problem(409, "studio_version_conflict"));
    reload.mockResolvedValueOnce(fresh);

    queue.edit([addClip(CLIP_ID, 1_000)], "Added a clip");
    await queue.flush();

    expect(notices).toEqual([{ kind: "discarded" }]);
    expect(send).toHaveBeenCalledTimes(1);
    expect(queue.getSnapshot()).toMatchObject({ version: 4, status: "idle" });
    expect(queue.getSnapshot().document).toEqual(normalizeDocument(fresh.document));
  });

  it("rolls a refused revision back and names the operation code", async () => {
    const start = withClips(1, []);
    const { queue, send, notices } = setup(start);
    send.mockRejectedValueOnce(problem(422, "studio_clip_overlap"));

    queue.edit([addClip(CLIP_ID, 0)], "Added a clip");
    await queue.flush();

    expect(notices).toEqual([
      {
        kind: "rejected",
        code: "studio_clip_overlap",
        detail: "studio_clip_overlap detail",
        local: false,
      },
    ]);
    expect(queue.getSnapshot().document).toEqual(normalizeDocument(start.document));
    expect(queue.getSnapshot().status).toBe("idle");
  });

  it.each([
    [422, "content_blocked"],
    [409, "content_held"],
    [422, "policy_harassment"],
  ])("rolls back a %i %s safety refusal of clip text instead of retrying", async (status, code) => {
    const start = withClips(1, []);
    const { queue, send, notices } = setup(start);
    send.mockRejectedValueOnce(problem(status, code));

    queue.edit([addClip(CLIP_ID, 0)], "Added a clip");
    await queue.flush();

    expect(send).toHaveBeenCalledTimes(1);
    expect(notices).toEqual([expect.objectContaining({ kind: "rejected", code, local: false })]);
    expect(queue.getSnapshot().document).toEqual(normalizeDocument(start.document));
  });

  it("refuses an invalid edit locally without sending anything", () => {
    const { queue, send, notices } = setup(withClips(1, [videoClip(CLIP_ID, 0, 3_000)]));

    expect(queue.edit([addClip(PLACEHOLDER, 1_000)], "Added a clip")).toBe(false);

    expect(send).not.toHaveBeenCalled();
    expect(notices).toEqual([
      expect.objectContaining({ kind: "rejected", code: "studio_clip_overlap", local: true }),
    ]);
  });

  it("keeps edits that could not be sent and says it will try again", async () => {
    const { queue, send, notices } = setup();
    send.mockRejectedValueOnce(ApiError.ofKind("network"));

    queue.edit([addClip(CLIP_ID, 0)], "Added a clip");
    const idle = queue.flush();
    await vi.waitFor(() => {
      expect(notices).toEqual([{ kind: "offline", willRetry: true }]);
    });

    expect(queue.getSnapshot().status).toBe("pending");
    expect(queue.getSnapshot().document.tracks[0]?.clips).toHaveLength(1);
    queue.dispose();
    await idle;
  });

  it("adopts a newer project from the agent or another tab and keeps local edits on top", () => {
    const { queue } = setup();
    queue.edit([addClip(CLIP_ID, 0)], "Added a clip");

    queue.adopt(withClips(2, [videoClip(SECOND_CLIP_ID, 5_000, 1_000)]));

    expect(queue.getSnapshot().version).toBe(2);
    expect(queue.getSnapshot().document.tracks[0]?.clips.map((clip) => clip.id)).toEqual([
      CLIP_ID,
      SECOND_CLIP_ID,
    ]);
    queue.dispose();
  });
});
