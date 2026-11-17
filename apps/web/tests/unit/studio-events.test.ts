import { afterEach, describe, expect, it, vi } from "vitest";

import { AgentStreamEndedError, runAgentTurn } from "@/features/studio/api/studio-events.api";
import { applyTurnEvent } from "@/features/studio/hooks/use-agent-chat";
import { applyAssetEvent } from "@/features/studio/hooks/use-studio-assets";
import {
  parseAgentEvent,
  parseAssetEvent,
  parseExportEvent,
} from "@/features/studio/schemas/studio.schema";
import type { AgentTurnEvent, ChatMessage } from "@/features/studio/types/studio.types";
import { ApiError } from "@/lib/api/api-error";

import {
  asset,
  ASSET_ID,
  exportView,
  project,
  PROJECT_ID,
  revisionResult,
} from "./studio-fixtures";

const TURN_ID = "018f0000-0000-7000-8000-0000000000c1";

const frame = (event: string, payload: unknown) => ({ event, data: JSON.stringify(payload) });

const streamOf = (chunks: readonly string[]): ReadableStream<Uint8Array> => {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
};

const sseResponse = (chunks: readonly string[]) =>
  new Response(streamOf(chunks), {
    status: 200,
    headers: { "content-type": "text/event-stream" },
  });

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Studio asset events", () => {
  it("parses snapshots, single changes and removals and ignores anything else", () => {
    const ready = asset();
    expect(parseAssetEvent(frame("snapshot", { assets: [ready] }))).toEqual({
      type: "snapshot",
      assets: [ready],
    });
    expect(parseAssetEvent(frame("asset", ready))).toEqual({ type: "asset", asset: ready });
    expect(parseAssetEvent(frame("asset_removed", { assetId: ASSET_ID }))).toEqual({
      type: "asset_removed",
      assetId: ASSET_ID,
    });
    expect(parseAssetEvent(frame("asset", { id: "nope" }))).toBeNull();
    expect(parseAssetEvent({ event: "asset", data: "not json" })).toBeNull();
    expect(parseAssetEvent(frame("heartbeat", {}))).toBeNull();
  });

  it("applies the events to the cached media list", () => {
    const processing = asset({ status: "processing" });
    const other = asset({ id: "018f0000-0000-7000-8000-000000000099", label: "Voice.wav" });

    const updated = applyAssetEvent([processing], { type: "asset", asset: asset() });
    const added = applyAssetEvent(updated, { type: "asset", asset: other });
    const removed = applyAssetEvent(added, { type: "asset_removed", assetId: ASSET_ID });

    expect(updated.map((item) => item.status)).toEqual(["ready"]);
    expect(added).toHaveLength(2);
    expect(removed.map((item) => item.id)).toEqual([other.id]);
    expect(applyAssetEvent(removed, { type: "snapshot", assets: [processing] })).toEqual([
      processing,
    ]);
  });
});

describe("Studio export events", () => {
  it("parses the snapshot and progress frames into export views", () => {
    const view = exportView({ status: "encoding", progress: 40 });

    expect(parseExportEvent(frame("snapshot", view))).toEqual({ type: "snapshot", view });
    expect(parseExportEvent(frame("progress", view))).toEqual({ type: "progress", view });
    expect(parseExportEvent(frame("progress", { status: "encoding" }))).toBeNull();
    expect(parseExportEvent(frame("other", view))).toBeNull();
  });
});

describe("Studio agent turn events", () => {
  const result = revisionResult(
    project({ version: 2 }),
    [{ op: "set_project", aspect: "9:16" }],
    "agent",
  );

  it("parses started, completed and failed turns", () => {
    expect(parseAgentEvent(frame("turn.started", { turnId: TURN_ID, creditsReserved: 2 }))).toEqual(
      {
        type: "turn.started",
        turnId: TURN_ID,
        creditsReserved: 2,
      },
    );
    expect(
      parseAgentEvent(
        frame("turn.completed", {
          turnId: TURN_ID,
          reply: "Done.",
          summary: "Changed the shape to 9:16",
          creditsCharged: 2,
          steps: 1,
          result,
        }),
      ),
    ).toMatchObject({
      type: "turn.completed",
      creditsCharged: 2,
      result: { revision: { number: 2 } },
    });
    expect(
      parseAgentEvent(
        frame("turn.failed", { turnId: TURN_ID, code: "policy_prompt_injection", message: "No." }),
      ),
    ).toEqual({
      type: "turn.failed",
      turnId: TURN_ID,
      code: "policy_prompt_injection",
      message: "No.",
    });
    expect(parseAgentEvent(frame("turn.completed", { turnId: TURN_ID }))).toBeNull();
  });

  it("turns events into the reply the chat shows", () => {
    const pending: ChatMessage = { id: "m", role: "agent", text: "", status: "pending" };
    const started = applyTurnEvent(pending, {
      type: "turn.started",
      turnId: TURN_ID,
      creditsReserved: 2,
    });
    const completed: AgentTurnEvent = {
      type: "turn.completed",
      turnId: TURN_ID,
      reply: "Done.",
      summary: "Changed the shape to 9:16",
      creditsCharged: 2,
      steps: 1,
      result,
    };

    expect(started.creditsReserved).toBe(2);
    expect(applyTurnEvent(started, completed)).toMatchObject({
      status: "done",
      text: "Done.",
      summary: "Changed the shape to 9:16",
      revisionNumber: 2,
      creditsCharged: 2,
    });
    expect(applyTurnEvent(started, { ...completed, result: null }).summary).toBe(
      "No changes to the timeline.",
    );
    expect(
      applyTurnEvent(started, {
        type: "turn.failed",
        turnId: TURN_ID,
        code: "studio_agent_budget_exceeded",
        message: "",
      }),
    ).toMatchObject({
      status: "failed",
      errorCode: "studio_agent_budget_exceeded",
      text: "That request needs more work than one turn allows. Ask for one change at a time.",
    });
    expect(
      applyTurnEvent(started, {
        type: "turn.failed",
        turnId: TURN_ID,
        code: "policy_prompt_injection",
        message: "The request cannot be carried out.",
      }).text,
    ).toContain("content rules");
  });

  it("posts the turn as JSON and reads frames split across chunks", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        sseResponse([
          `event: turn.started\ndata: {"turnId":"${TURN_ID}","creditsReserved":2}\n\n: heartbeat\n\n`,
          `event: turn.failed\ndata: {"turnId":"${TURN_ID}",`,
          `"code":"llm_timeout","message":"Slow."}\n\n`,
        ]),
      );
    vi.stubGlobal("fetch", fetchMock);
    const events: AgentTurnEvent[] = [];

    const final = await runAgentTurn(
      PROJECT_ID,
      { message: "Add a title", baseVersion: 3 },
      { signal: new AbortController().signal, onEvent: (event) => events.push(event) },
    );

    expect(events.map((event) => event.type)).toEqual(["turn.started", "turn.failed"]);
    expect(final).toMatchObject({ type: "turn.failed", code: "llm_timeout" });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit & { body: string }];
    expect(url).toMatch(new RegExp(`/v1/studio/projects/${PROJECT_ID}/agent$`));
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ message: "Add a title", baseVersion: 3 });
  });

  it("raises the problem when the turn is refused before it starts", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            type: "urn:motionile:problem:studio_agent_unavailable",
            title: "The Studio agent is not available right now",
            status: 503,
            code: "studio_agent_unavailable",
            detail: null,
          }),
          { status: 503, headers: { "content-type": "application/problem+json" } },
        ),
      ),
    );

    const failure = await runAgentTurn(
      PROJECT_ID,
      { message: "Add captions", baseVersion: 1 },
      { signal: new AbortController().signal, onEvent: () => undefined },
    ).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as ApiError).code).toBe("studio_agent_unavailable");
  });

  it("reports a stream that ends before the turn finished", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          sseResponse([
            `event: turn.started\ndata: {"turnId":"${TURN_ID}","creditsReserved":2}\n\n`,
          ]),
        ),
    );

    await expect(
      runAgentTurn(
        PROJECT_ID,
        { message: "Cut silences", baseVersion: 1 },
        { signal: new AbortController().signal, onEvent: () => undefined },
      ),
    ).rejects.toBeInstanceOf(AgentStreamEndedError);
  });
});
