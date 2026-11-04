import { type EventSourceMessage, fetchEventSource } from "@microsoft/fetch-event-source";

import { env } from "@/config/env";
import {
  MAX_RECONNECT_DELAY_MS,
  MAX_STREAM_FAILURES,
  reconnectDelayMs,
} from "@/features/generation/api/job-events.api";
import {
  isPublicationSettled,
  parsePublicationEvent,
  parsePublicationSnapshot,
  publicationIdSchema,
} from "@/features/publishing/schemas/publication.schema";
import type { PublicationStreamHandlers } from "@/features/publishing/types/publication.types";
import { ApiError } from "@/lib/api/api-error";
import { refreshSession } from "@/lib/auth/refresh";

export const PUBLICATION_SNAPSHOT_EVENT = "snapshot";
export const PUBLICATION_MESSAGE_EVENT = "publication_event";

export type PublicationStreamOutcome = "settled" | "aborted" | "polling";

const FATAL_STATUSES: ReadonlySet<number> = new Set([401, 403, 404]);

class StreamClosedError extends Error {
  constructor() {
    super("The event stream closed before the publication finished.");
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

export const followPublicationEvents = async (
  publicationId: string,
  handlers: PublicationStreamHandlers,
): Promise<PublicationStreamOutcome> => {
  const url = `${env.NEXT_PUBLIC_API_URL}/v1/publications/${publicationIdSchema.parse(publicationId)}/events`;
  const progress = { failures: 0, settled: false };

  const handleMessage = (message: EventSourceMessage): void => {
    if (message.event === PUBLICATION_SNAPSHOT_EVENT) {
      const publication = parsePublicationSnapshot(message.data);
      if (publication !== null) {
        progress.settled ||= isPublicationSettled(publication);
        handlers.onSnapshot(publication);
      }
      return;
    }
    if (message.event === PUBLICATION_MESSAGE_EVENT) {
      const event = parsePublicationEvent(message.data);
      if (event !== null) {
        handlers.onEvent(event);
      }
    }
  };

  handlers.onState("connecting");
  try {
    await fetchEventSource(url, {
      signal: handlers.signal,
      method: "GET",
      credentials: "include",
      cache: "no-store",
      headers: { Accept: "text/event-stream" },
      fetch: authenticatedFetch,
      onopen: async (response) => {
        if (!response.ok) {
          throw await failureFrom(response);
        }
        if (!(response.headers.get("content-type") ?? "").startsWith("text/event-stream")) {
          throw ApiError.ofKind("network");
        }
        progress.failures = 0;
        handlers.onState("live");
      },
      onmessage: handleMessage,
      onclose: () => {
        if (!progress.settled) {
          throw new StreamClosedError();
        }
      },
      onerror: (error: unknown) => {
        if (progress.settled || handlers.signal.aborted || isFatal(error)) {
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
    if (progress.settled) {
      return "settled";
    }
    handlers.onState("polling");
    return "polling";
  }
  if (progress.settled) {
    return "settled";
  }
  return handlers.signal.aborted ? "aborted" : "polling";
};
