import { QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { creditsKeys } from "@/features/credits/query-keys";
import { usePublicationLive } from "@/features/publishing/hooks/use-publication-live";
import { publishingKeys } from "@/features/publishing/query-keys";
import type { Publication } from "@/features/publishing/types/publication.types";

import { publication, PUBLICATION_ID, target, YOUTUBE_TARGET_ID } from "./publication-fixtures";
import { makeTestQueryClient } from "./render-with-query";

interface StreamOptions {
  headers: Record<string, string>;
  credentials: string;
  fetch: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
  onopen: (response: Response) => Promise<void>;
  onmessage: (message: { id: string; event: string; data: string }) => void;
  onclose: () => void;
  onerror: (error: unknown) => number | undefined;
  signal: AbortSignal;
}

const sse = vi.hoisted(() => ({
  options: null as StreamOptions | null,
  settle: null as { resolve: () => void; reject: (error: unknown) => void } | null,
  fetchEventSource: vi.fn(),
}));
const refresh = vi.hoisted(() => ({ refreshSession: vi.fn() }));
const api = vi.hoisted(() => ({ getPublication: vi.fn() }));

vi.mock("@microsoft/fetch-event-source", () => ({ fetchEventSource: sse.fetchEventSource }));
vi.mock("@/lib/auth/refresh", () => refresh);
vi.mock("@/features/publishing/api/publications.api", () => api);

const streamResponse = () =>
  new Response(null, { status: 200, headers: { "content-type": "text/event-stream" } });

const problemResponse = (status: number) =>
  new Response(
    JSON.stringify({ type: "urn:motionile:problem:x", title: "Problem", status, code: "problem" }),
    { status, headers: { "content-type": "application/problem+json" } },
  );

const options = (): StreamOptions => {
  if (sse.options === null) {
    throw new Error("The stream was not opened.");
  }
  return sse.options;
};

const snapshotFrame = (view: Publication) => ({
  id: "",
  event: "snapshot",
  data: JSON.stringify(view),
});

const messageFrame = (body: Record<string, unknown>) => ({
  id: "",
  event: "publication_event",
  data: JSON.stringify({
    type: "target.published",
    publicationId: PUBLICATION_ID,
    publicationStatus: "publishing",
    at: "2026-11-03T10:05:00+00:00",
    targetId: YOUTUBE_TARGET_ID,
    targetStatus: "published",
    platform: "youtube",
    detail: {},
    ...body,
  }),
});

const running = publication({
  status: "publishing",
  summary: { ...publication().summary, inFlight: 1, published: 0 },
  targets: [target({ status: "uploading", externalUrl: null, publishedAt: null })],
});

const mount = (client = makeTestQueryClient()) => {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const hook = renderHook(() => usePublicationLive(PUBLICATION_ID), { wrapper });
  return { client, ...hook };
};

const cached = (client: ReturnType<typeof makeTestQueryClient>) =>
  client.getQueryData<Publication>(publishingKeys.publication(PUBLICATION_ID));

beforeEach(() => {
  vi.clearAllMocks();
  sse.options = null;
  api.getPublication.mockResolvedValue(running);
  sse.fetchEventSource.mockImplementation((_url: string, opened: StreamOptions) => {
    sse.options = opened;
    return new Promise<void>((resolve, reject) => {
      sse.settle = { resolve, reject };
    });
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("usePublicationLive", () => {
  it("opens the stream with the session cookie and reports it live", async () => {
    const { result } = mount();

    expect(sse.fetchEventSource).toHaveBeenCalledWith(
      expect.stringContaining(`/v1/publications/${PUBLICATION_ID}/events`),
      expect.objectContaining({ credentials: "include" }),
    );
    expect(result.current.connection).toBe("connecting");

    await options().onopen(streamResponse());

    await waitFor(() => {
      expect(result.current.connection).toBe("live");
    });
  });

  it("replaces the cached publication with each snapshot", async () => {
    const { client } = mount();
    await waitFor(() => {
      expect(cached(client)?.status).toBe("publishing");
    });

    options().onmessage(
      snapshotFrame(
        publication({
          status: "publishing",
          targets: [target({ status: "publishing", externalUrl: null })],
        }),
      ),
    );

    await waitFor(() => {
      expect(cached(client)?.targets[0]?.status).toBe("publishing");
    });
  });

  it("merges a change message into the cached target before the next snapshot", async () => {
    const { client } = mount();
    await waitFor(() => {
      expect(cached(client)?.targets[0]?.status).toBe("uploading");
    });

    options().onmessage(
      messageFrame({ targetStatus: "published", publicationStatus: "completed" }),
    );

    await waitFor(() => {
      expect(cached(client)?.targets[0]?.status).toBe("published");
    });
    expect(cached(client)?.status).toBe("completed");
  });

  it("ignores messages it cannot read", async () => {
    const { client } = mount();
    await waitFor(() => {
      expect(cached(client)).toBeDefined();
    });

    options().onmessage({ id: "", event: "publication_event", data: "{broken" });
    options().onmessage({ id: "", event: "snapshot", data: "{}" });

    expect(cached(client)?.targets[0]?.status).toBe("uploading");
  });

  it("refreshes the lists and the wallet when a snapshot settles the publication", async () => {
    const { client } = mount();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    await options().onopen(streamResponse());

    options().onmessage(snapshotFrame(publication()));

    expect(invalidate).toHaveBeenCalledWith({ queryKey: publishingKeys.publicationLists() });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: creditsKeys.wallet() });
    expect(() => {
      options().onclose();
    }).not.toThrow();
  });

  it("treats a close before the publication settled as a failure to retry", async () => {
    mount();
    await options().onopen(streamResponse());

    expect(() => {
      options().onclose();
    }).toThrow();
  });

  it("backs off exponentially, then falls back to polling", async () => {
    const { result } = mount();
    await options().onopen(streamResponse());

    expect(options().onerror(new TypeError("offline"))).toBe(1000);
    await waitFor(() => {
      expect(result.current.connection).toBe("reconnecting");
    });
    expect(options().onerror(new TypeError("offline"))).toBe(2000);
    expect(options().onerror(new TypeError("offline"))).toBe(4000);
    expect(() => options().onerror(new TypeError("offline"))).toThrow();
    sse.settle?.reject(new TypeError("offline"));

    await waitFor(() => {
      expect(result.current.connection).toBe("polling");
    });
  });

  it("resets the failure count once a connection opens", async () => {
    mount();

    expect(options().onerror(new TypeError("offline"))).toBe(1000);
    expect(options().onerror(new TypeError("offline"))).toBe(2000);
    await options().onopen(streamResponse());

    expect(options().onerror(new TypeError("offline"))).toBe(1000);
  });

  it("does not retry when the publication is gone or the response is not a stream", async () => {
    mount();

    const missing = await options()
      .onopen(problemResponse(404))
      .catch((error: unknown) => error);

    expect(() => options().onerror(missing)).toThrow();
    await expect(options().onopen(new Response("x", { status: 200 }))).rejects.toBeDefined();
  });

  it("refreshes the session once on a 401 and retries the request", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(problemResponse(401))
      .mockResolvedValueOnce(streamResponse());
    vi.stubGlobal("fetch", fetchMock);
    refresh.refreshSession.mockResolvedValue(undefined);
    mount();

    const response = await options().fetch("http://api.test/events", { headers: {} });

    expect(response.status).toBe(200);
    expect(refresh.refreshSession).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("drops the stream once the loaded publication is already settled", async () => {
    api.getPublication.mockResolvedValue(publication());
    const { result } = mount();
    const { signal } = options();

    await waitFor(() => {
      expect(result.current.connection).toBeNull();
    });
    expect(signal.aborted).toBe(true);
  });

  it("aborts the stream on unmount", async () => {
    const { unmount } = mount();
    await options().onopen(streamResponse());
    const { signal } = options();

    unmount();

    expect(signal.aborted).toBe(true);
  });
});
