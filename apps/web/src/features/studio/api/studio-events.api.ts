import { type EventSourceMessage, fetchEventSource } from "@microsoft/fetch-event-source";
import { z } from "zod";

import { env } from "@/config/env";
import { createSseParser, type SseFrame } from "@/features/admin-render/sse";
import {
  MAX_RECONNECT_DELAY_MS,
  MAX_STREAM_FAILURES,
  reconnectDelayMs,
} from "@/features/generation/api/job-events.api";
import {
  agentTurnRequestSchema,
  isExportActive,
  parseAgentEvent,
  parseAssetEvent,
  parseExportEvent,
} from "@/features/studio/schemas/studio.schema";
import type {
  AgentTurnEvent,
  AgentTurnHandlers,
  AssetStreamEvent,
  ExportStreamEvent,
  StreamConnection,
} from "@/features/studio/types/studio.types";
import { ApiError } from "@/lib/api/api-error";
import { readCsrfToken } from "@/lib/auth/cookies";
import { refreshSession } from "@/lib/auth/refresh";

export type StreamOutcome = "finished" | "aborted" | "polling";

export interface StreamHandlers<Event> {
  signal: AbortSignal;
  onState: (state: StreamConnection) => void;
  onEvent: (event: Event) => void;
}

const FATAL_STATUSES: ReadonlySet<number> = new Set([401, 403, 404, 503]);
const EVENT_STREAM_TYPE = "text/event-stream";

class StreamClosedError extends Error {
  constructor() {
    super("The event stream closed early.");
    this.name = "StreamClosedError";
  }
}

const failureFrom = async (response: Response): Promise<ApiError> =>
  ApiError.fromResponse({
    status: response.status,
    body: await response.text().catch(() => ""),
    getHeader: (name) => response.headers.get(name),
  });

const isFatal = (error: unknown): boolean => {
  const normalized = ApiError.from(error);
  return normalized.status !== null && FATAL_STATUSES.has(normalized.status);
};

const retryDelayMs = (error: unknown, failures: number): number => {
  const retryAfter = ApiError.from(error).retryAfterSeconds;
  const backoff = reconnectDelayMs(failures);
  return retryAfter === null
    ? backoff
    : Math.min(Math.max(backoff, retryAfter * 1_000), MAX_RECONNECT_DELAY_MS);
};

const authenticatedFetch = async (
  input: RequestInfo | URL,
  init?: RequestInit,
): Promise<Response> => {
  const first = await fetch(input, init);
  if (first.status !== 401) {
    return first;
  }
  await refreshSession();
  return fetch(input, init);
};

const toFrame = (message: EventSourceMessage): SseFrame => ({
  event: message.event,
  data: message.data,
});

const follow = async <Event>(
  url: string,
  handlers: StreamHandlers<Event>,
  parse: (frame: SseFrame) => Event | null,
  isFinal: (event: Event) => boolean,
): Promise<StreamOutcome> => {
  const progress = { failures: 0, finished: false };
  handlers.onState("connecting");
  try {
    await fetchEventSource(url, {
      signal: handlers.signal,
      method: "GET",
      credentials: "include",
      cache: "no-store",
      openWhenHidden: true,
      headers: { Accept: EVENT_STREAM_TYPE },
      fetch: authenticatedFetch,
      onopen: async (response) => {
        if (!response.ok) {
          throw await failureFrom(response);
        }
        if (!(response.headers.get("content-type") ?? "").startsWith(EVENT_STREAM_TYPE)) {
          throw ApiError.ofKind("network");
        }
        progress.failures = 0;
        handlers.onState("live");
      },
      onmessage: (message) => {
        const event = parse(toFrame(message));
        if (event !== null) {
          progress.finished ||= isFinal(event);
          handlers.onEvent(event);
        }
      },
      onclose: () => {
        if (!progress.finished) {
          throw new StreamClosedError();
        }
      },
      onerror: (error: unknown) => {
        if (progress.finished || handlers.signal.aborted || isFatal(error)) {
          throw error;
        }
        progress.failures += 1;
        if (progress.failures >= MAX_STREAM_FAILURES) {
          throw error;
        }
        handlers.onState("reconnecting");
        return retryDelayMs(error, progress.failures);
      },
    });
  } catch {
    if (handlers.signal.aborted) {
      return "aborted";
    }
    if (progress.finished) {
      return "finished";
    }
    handlers.onState("polling");
    return "polling";
  }
  if (progress.finished) {
    return "finished";
  }
  return handlers.signal.aborted ? "aborted" : "polling";
};

export const followAssets = (
  projectId: string,
  handlers: StreamHandlers<AssetStreamEvent>,
): Promise<StreamOutcome> =>
  follow(
    `${env.NEXT_PUBLIC_API_URL}/v1/studio/projects/${z.uuid().parse(projectId)}/assets/events`,
    handlers,
    parseAssetEvent,
    () => false,
  );

export const followExport = (
  exportId: string,
  handlers: StreamHandlers<ExportStreamEvent>,
): Promise<StreamOutcome> =>
  follow(
    `${env.NEXT_PUBLIC_API_URL}/v1/studio/exports/${z.uuid().parse(exportId)}/events`,
    handlers,
    parseExportEvent,
    (event) => !isExportActive(event.view),
  );

const postTurn = async (url: string, body: string, signal: AbortSignal): Promise<Response> => {
  const send = (): Promise<Response> => {
    const csrf = readCsrfToken();
    return fetch(url, {
      method: "POST",
      credentials: "include",
      cache: "no-store",
      signal,
      headers: {
        Accept: EVENT_STREAM_TYPE,
        "Content-Type": "application/json",
        ...(csrf === null ? {} : { "X-CSRF-Token": csrf }),
      },
      body,
    });
  };
  const first = await send();
  if (first.status !== 401) {
    return first;
  }
  await refreshSession();
  return send();
};

export class AgentStreamEndedError extends Error {
  constructor() {
    super("The agent stopped answering before the turn finished.");
    this.name = "AgentStreamEndedError";
  }
}

export const runAgentTurn = async (
  projectId: string,
  input: { message: string; baseVersion: number },
  handlers: AgentTurnHandlers,
): Promise<AgentTurnEvent> => {
  const url = `${env.NEXT_PUBLIC_API_URL}/v1/studio/projects/${z.uuid().parse(projectId)}/agent`;
  const body = JSON.stringify(agentTurnRequestSchema.parse(input));
  let response: Response;
  try {
    response = await postTurn(url, body, handlers.signal);
  } catch (error) {
    throw ApiError.from(error);
  }
  if (!response.ok) {
    throw await failureFrom(response);
  }
  const reader = response.body?.getReader();
  if (reader === undefined) {
    throw ApiError.ofKind("network");
  }
  const outcome: { final: AgentTurnEvent | null } = { final: null };
  const parser = createSseParser((frame) => {
    const event = parseAgentEvent(frame);
    if (event === null) {
      return;
    }
    if (event.type !== "turn.started") {
      outcome.final = event;
    }
    handlers.onEvent(event);
  });
  const decoder = new TextDecoder();
  try {
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) {
        break;
      }
      parser.push(decoder.decode(chunk.value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.flush();
  } catch (error) {
    throw ApiError.from(error);
  }
  if (outcome.final === null) {
    throw new AgentStreamEndedError();
  }
  return outcome.final;
};
