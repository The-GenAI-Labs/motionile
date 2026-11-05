import type { ErrorEvent } from "@sentry/nextjs";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  buildErrorTrackingOptions,
  initErrorTracking,
  isErrorTrackingEnabled,
  PRIVATE_DATA_COLLECTION,
  scrubEvent,
} from "@/lib/error-tracking/options";

const sentry = vi.hoisted(() => ({
  init: vi.fn(),
  captureException: vi.fn(),
  captureRequestError: vi.fn(),
  captureRouterTransitionStart: vi.fn(),
}));

vi.mock("@sentry/nextjs", () => sentry);

const DSN = "https://publickey@o123.ingest.sentry.io/456";
const SHA = "0123456789abcdef0123456789abcdef01234567";

const baseEnv = {
  NEXT_PUBLIC_SENTRY_DSN: DSN,
  NEXT_PUBLIC_SITE_URL: "https://motionile.com",
  NEXT_PUBLIC_RELEASE_VERSION: undefined,
  VERCEL_ENV: undefined,
  VERCEL_GIT_COMMIT_SHA: undefined,
};

const flushImports = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  for (const mock of Object.values(sentry)) {
    mock.mockReset();
  }
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("error tracking options", () => {
  it("is disabled and never initialises without a DSN", () => {
    const init = vi.fn();
    const withoutDsn = { ...baseEnv, NEXT_PUBLIC_SENTRY_DSN: undefined };

    expect(isErrorTrackingEnabled(withoutDsn)).toBe(false);
    expect(buildErrorTrackingOptions(withoutDsn)).toBeUndefined();
    expect(initErrorTracking(init, withoutDsn)).toBe(false);
    expect(init).not.toHaveBeenCalled();
  });

  it("initialises once with errors only and every data collection opt-out", () => {
    const init = vi.fn();

    expect(initErrorTracking(init, { ...baseEnv, VERCEL_ENV: "preview" })).toBe(true);
    expect(init).toHaveBeenCalledOnce();
    const [options] = init.mock.calls[0] as [Record<string, unknown>];
    expect(options).toEqual({
      dsn: DSN,
      environment: "preview",
      tracesSampleRate: 0,
      dataCollection: {
        userInfo: false,
        cookies: false,
        httpHeaders: false,
        httpBodies: [],
        urlQueryParams: false,
        stackFrameVariables: false,
        graphQL: { document: false, variables: false },
        genAI: { inputs: false, outputs: false },
        databaseQueryData: false,
        queues: false,
      },
      beforeSend: scrubEvent,
    });
    expect(options).not.toHaveProperty("sendDefaultPii");
    expect(options).not.toHaveProperty("tunnel");
    expect(options).not.toHaveProperty("integrations");
    expect(options).not.toHaveProperty("replaysSessionSampleRate");
    expect(options).not.toHaveProperty("replaysOnErrorSampleRate");
    expect(PRIVATE_DATA_COLLECTION).toBe(options["dataCollection"]);
  });

  it("uses the release version, then the commit SHA", () => {
    expect(
      buildErrorTrackingOptions({ ...baseEnv, NEXT_PUBLIC_RELEASE_VERSION: "web@2.0.0" })?.release,
    ).toBe("web@2.0.0");
    expect(buildErrorTrackingOptions({ ...baseEnv, VERCEL_GIT_COMMIT_SHA: SHA })?.release).toBe(
      SHA,
    );
    expect(buildErrorTrackingOptions(baseEnv)).not.toHaveProperty("release");
    expect(buildErrorTrackingOptions(baseEnv)?.environment).toBe("self-hosted");
  });
});

describe("scrubbing events", () => {
  it("removes the user, cookies, headers, body and query string", () => {
    const event: ErrorEvent = {
      type: undefined,
      message: "boom",
      user: { id: "user-1", email: "person@example.com", ip_address: "203.0.113.9" },
      request: {
        url: "https://motionile.com/billing/status/abc?token=secret#section",
        method: "GET",
        cookies: { mo_session: "secret" },
        headers: { authorization: "Bearer secret" },
        data: { password: "secret" },
        query_string: "token=secret",
      },
    };

    const scrubbed = scrubEvent(event);

    expect(scrubbed).toEqual({
      type: undefined,
      message: "boom",
      request: { url: "https://motionile.com/billing/status/abc", method: "GET" },
    });
    expect(JSON.stringify(scrubbed)).not.toContain("secret");
  });

  it("keeps an event without request data", () => {
    expect(scrubEvent({ type: undefined, message: "boom" })).toEqual({
      type: undefined,
      message: "boom",
    });
  });
});

describe("runtime entry points", () => {
  it("does not load the SDK in the browser without a DSN", async () => {
    const client = await import("@/instrumentation-client");
    client.onRouterTransitionStart("/pricing", "push");
    await flushImports();

    expect(sentry.init).not.toHaveBeenCalled();
    expect(sentry.captureRouterTransitionStart).not.toHaveBeenCalled();
  });

  it("initialises the browser SDK and forwards router transitions with a DSN", async () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", DSN);

    const client = await import("@/instrumentation-client");
    const options = await import("@/lib/error-tracking/options");
    client.onRouterTransitionStart("/pricing", "push");

    await vi.waitFor(() => {
      expect(sentry.captureRouterTransitionStart).toHaveBeenCalledWith("/pricing", "push");
    });
    expect(sentry.init).toHaveBeenCalledOnce();
    expect(sentry.init).toHaveBeenCalledWith(
      expect.objectContaining({ dsn: DSN, tracesSampleRate: 0, beforeSend: options.scrubEvent }),
    );
  });

  it("initialises the server SDK for the Node.js and edge runtimes only with a DSN", async () => {
    vi.stubEnv("NEXT_RUNTIME", "nodejs");
    await (await import("@/instrumentation")).register();
    expect(sentry.init).not.toHaveBeenCalled();

    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", DSN);
    await (await import("@/instrumentation")).register();
    expect(sentry.init).toHaveBeenCalledOnce();

    vi.resetModules();
    vi.stubEnv("NEXT_RUNTIME", "edge");
    await (await import("@/instrumentation")).register();
    expect(sentry.init).toHaveBeenCalledTimes(2);
    expect(sentry.init).toHaveBeenLastCalledWith(
      expect.objectContaining({ dsn: DSN, dataCollection: PRIVATE_DATA_COLLECTION }),
    );
  });

  it("reports request errors only with a DSN", async () => {
    const error = new Error("boom");
    const request = { path: "/pricing", method: "GET", headers: {} };
    const context = {
      routerKind: "App Router" as const,
      routePath: "/pricing",
      routeType: "render" as const,
      renderSource: "react-server-components" as const,
      revalidateReason: undefined,
      renderType: "dynamic" as const,
    };

    await (await import("@/instrumentation")).onRequestError(error, request, context);
    expect(sentry.captureRequestError).not.toHaveBeenCalled();

    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", DSN);
    await (await import("@/instrumentation")).onRequestError(error, request, context);
    expect(sentry.captureRequestError).toHaveBeenCalledWith(error, request, context);
  });
});

describe("error pages", () => {
  it("report the error and keep the recovery actions when a DSN is set", async () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", DSN);
    const { default: ErrorPage } = await import("@/app/error");
    const error = Object.assign(new Error("boom"), { digest: "abc123" });

    render(<ErrorPage error={error} reset={vi.fn()} />);

    await vi.waitFor(() => {
      expect(sentry.captureException).toHaveBeenCalledWith(error);
    });
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to home" })).toHaveAttribute("href", "/");
  });

  it("report from the global error page with a DSN", async () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", DSN);
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { default: GlobalError } = await import("@/app/global-error");
    const error = new Error("boom");

    render(<GlobalError error={error} reset={vi.fn()} />);

    await vi.waitFor(() => {
      expect(sentry.captureException).toHaveBeenCalledWith(error);
    });
    expect(screen.getByRole("heading", { name: "Something went wrong" })).toBeInTheDocument();
    consoleError.mockRestore();
  });

  it("send nothing without a DSN", async () => {
    const { default: ErrorPage } = await import("@/app/error");

    render(<ErrorPage error={new Error("boom")} reset={vi.fn()} />);
    await flushImports();

    expect(sentry.captureException).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { name: "Something went wrong" })).toBeInTheDocument();
  });
});
