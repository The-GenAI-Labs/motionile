import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  type AxiosAdapter,
  AxiosError,
  AxiosHeaders,
  type InternalAxiosRequestConfig,
} from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type * as AuthApi from "@/features/auth/api/auth.api";
import { PhoneOptionNote } from "@/features/auth/components/phone-option-note";
import { signInAgainPath } from "@/features/auth/hooks/use-auth-mutations";
import { ReauthenticationHost } from "@/features/reauthentication/components/reauthentication-host";
import {
  preferredMethod,
  proofRequest,
} from "@/features/reauthentication/schemas/reauthentication.schema";
import { useReauthenticationStore } from "@/features/reauthentication/store/reauthentication.store";
import type { ReauthenticationStatus } from "@/features/reauthentication/types/reauthentication.types";
import { ApiError } from "@/lib/api/api-error";
import { createApiClient } from "@/lib/api/client";
import {
  registerReauthenticationHandler,
  requestReauthentication,
} from "@/lib/auth/reauthentication";

import { renderWithQuery } from "./render-with-query";

const mocks = vi.hoisted(() => ({
  reauthenticationStatus: vi.fn(),
  requestReauthenticationCode: vi.fn(),
  reauthenticate: vi.fn(),
}));

const authMocks = vi.hoisted(() => ({ logout: vi.fn() }));

vi.mock("@/features/reauthentication/api/reauthentication.api", () => mocks);
vi.mock("@/features/auth/api/auth.api", async (importOriginal) => ({
  ...(await importOriginal<typeof AuthApi>()),
  logout: authMocks.logout,
}));
vi.mock("@/features/reauthentication/components/lazy-reauthentication-dialog", async () => {
  const { ReauthenticationDialog } =
    await import("@/features/reauthentication/components/reauthentication-dialog");
  return { LazyReauthenticationDialog: ReauthenticationDialog };
});

const status = (overrides: Partial<ReauthenticationStatus> = {}): ReauthenticationStatus => ({
  methods: ["password", "otp"],
  otpDestination: "r***@example.com",
  authenticatedAt: null,
  expiresAt: null,
  maxAgeSeconds: 600,
  ...overrides,
});

const REQUIRED = {
  type: "urn:motionile:problem:reauthentication_required",
  title: "Confirm it is you",
  status: 403,
  code: "reauthentication_required",
  maxAgeSeconds: 600,
};

const reject = (config: InternalAxiosRequestConfig, body: object, statusCode: number) =>
  Promise.reject(
    new AxiosError(
      "Request failed",
      "ERR_BAD_REQUEST",
      config,
      {},
      {
        status: statusCode,
        statusText: "Forbidden",
        data: body,
        headers: new AxiosHeaders(),
        config,
      },
    ),
  );

const respond = (config: InternalAxiosRequestConfig) =>
  Promise.resolve({
    data: { ok: true },
    status: 200,
    statusText: "OK",
    headers: new AxiosHeaders(),
    config,
  });

const confirmed = { authenticatedAt: "2026-11-15T10:00:00Z", expiresAt: "2026-11-15T10:10:00Z" };

beforeEach(() => {
  vi.clearAllMocks();
  mocks.reauthenticationStatus.mockResolvedValue(status());
  useReauthenticationStore.setState({ open: false, settle: null });
});

afterEach(() => {
  useReauthenticationStore.getState().finish(false);
  vi.unstubAllGlobals();
});

describe("reauthentication coordinator", () => {
  it("answers no without a handler and shares one pending confirmation", async () => {
    expect(await requestReauthentication()).toBe(false);
    let resolve: (value: boolean) => void = () => undefined;
    const handler = vi.fn(() => new Promise<boolean>((done) => (resolve = done)));
    const unregister = registerReauthenticationHandler(handler);

    const first = requestReauthentication();
    const second = requestReauthentication();
    resolve(true);

    expect(await first).toBe(true);
    expect(await second).toBe(true);
    expect(handler).toHaveBeenCalledTimes(1);
    unregister();
    expect(await requestReauthentication()).toBe(false);
  });

  it("treats a failing handler as a cancelled confirmation", async () => {
    const unregister = registerReauthenticationHandler(() => Promise.reject(new Error("closed")));

    expect(await requestReauthentication()).toBe(false);
    unregister();
  });
});

describe("api client re-authentication", () => {
  it("asks once, then retries the original request after a confirmation", async () => {
    const handler = vi.fn(() => Promise.resolve(true));
    const unregister = registerReauthenticationHandler(handler);
    const adapter = vi
      .fn<AxiosAdapter>()
      .mockImplementationOnce((config) => reject(config, REQUIRED, 403))
      .mockImplementationOnce(respond);
    const client = createApiClient("https://api.motionile.test");

    const response = await client.post("/v1/auth/logout-all", undefined, { adapter });

    expect(response.data).toEqual({ ok: true });
    expect(handler).toHaveBeenCalledTimes(1);
    expect(adapter).toHaveBeenCalledTimes(2);
    unregister();
  });

  it("keeps the problem when the user cancels and never loops", async () => {
    const handler = vi.fn(() => Promise.resolve(false));
    const unregister = registerReauthenticationHandler(handler);
    const client = createApiClient("https://api.motionile.test");

    await expect(
      client.post("/v1/auth/mfa/totp/setup", undefined, {
        adapter: (config) => reject(config, REQUIRED, 403),
      }),
    ).rejects.toMatchObject({ code: "reauthentication_required", status: 403 });
    unregister();

    const accepting = registerReauthenticationHandler(() => Promise.resolve(true));
    const adapter = vi.fn((config: InternalAxiosRequestConfig) => reject(config, REQUIRED, 403));
    await expect(client.post("/v1/auth/logout-all", undefined, { adapter })).rejects.toBeInstanceOf(
      ApiError,
    );
    expect(adapter).toHaveBeenCalledTimes(2);
    accepting();
  });
});

describe("reauthentication schema", () => {
  it("prefers the password, keeps it exactly as typed and trims only codes", () => {
    expect(preferredMethod(["totp", "otp", "password"])).toBe("password");
    expect(preferredMethod(["totp"])).toBe("totp");
    expect(preferredMethod([])).toBeNull();
    expect(proofRequest("password", "  spaced  ")).toEqual({
      method: "password",
      password: "  spaced  ",
    });
    expect(proofRequest("otp", " 123456 ")).toEqual({ method: "otp", code: "123456" });
    expect(proofRequest("recovery", "ABCDE-23456")).toEqual({
      method: "recovery",
      code: "abcde23456",
    });
    expect(preferredMethod(["recovery", "totp"])).toBe("totp");
  });

  it("builds a safe sign-in-again address that returns to the page", () => {
    expect(signInAgainPath("/settings/security?tab=mfa")).toBe(
      "/login?next=%2Fsettings%2Fsecurity%3Ftab%3Dmfa&reason=reauthenticate",
    );
    expect(signInAgainPath("https://evil.example/steal")).toBe(
      "/login?next=%2Fdashboard&reason=reauthenticate",
    );
  });
});

describe("reauthentication dialog", () => {
  it("confirms with the password and resolves the pending request", async () => {
    mocks.reauthenticate.mockResolvedValue(confirmed);
    const user = userEvent.setup();
    renderWithQuery(<ReauthenticationHost />);
    let outcome: Promise<boolean> = Promise.resolve(false);
    act(() => {
      outcome = requestReauthentication();
    });

    const dialog = await screen.findByRole("dialog", { name: "Confirm it is you" });
    await user.type(await screen.findByLabelText("Current password"), " my passphrase ");
    await user.click(screen.getByRole("button", { name: "Confirm" }));

    expect(await outcome).toBe(true);
    expect(mocks.reauthenticate.mock.calls[0]?.[0]).toEqual({
      method: "password",
      password: " my passphrase ",
    });
    await waitFor(() => {
      expect(dialog).not.toBeInTheDocument();
    });
  });

  it("sends a code to the primary contact and confirms with it", async () => {
    mocks.requestReauthenticationCode.mockResolvedValue({
      destination: "r***@example.com",
      channel: "email",
      expiresIn: 300,
      resendAfter: 60,
    });
    mocks.reauthenticate.mockResolvedValue(confirmed);
    const user = userEvent.setup();
    renderWithQuery(<ReauthenticationHost />);
    let outcome: Promise<boolean> = Promise.resolve(false);
    act(() => {
      outcome = requestReauthentication();
    });

    await user.click(await screen.findByRole("radio", { name: "Code by email or WhatsApp" }));
    expect(screen.getByText(/r\*\*\*@example\.com/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send code" }));
    await screen.findByText("Enter the code we sent to r***@example.com.");
    await user.type(screen.getByRole("textbox", { name: "Digit 1" }), "123456");
    await user.click(screen.getByRole("button", { name: "Confirm" }));

    expect(await outcome).toBe(true);
    expect(mocks.reauthenticate.mock.calls[0]?.[0]).toEqual({ method: "otp", code: "123456" });
  });

  it("offers the authenticator for enrolled users with a note that codes work once", async () => {
    mocks.reauthenticationStatus.mockResolvedValue(status({ methods: ["totp"] }));
    mocks.reauthenticate.mockResolvedValue(confirmed);
    const user = userEvent.setup();
    renderWithQuery(<ReauthenticationHost />);
    let outcome: Promise<boolean> = Promise.resolve(false);
    act(() => {
      outcome = requestReauthentication();
    });

    await user.type(await screen.findByLabelText("Authentication code"), "654321");
    expect(screen.getByText(/each code works once/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm" }));

    expect(await outcome).toBe(true);
    expect(mocks.reauthenticate.mock.calls[0]?.[0]).toEqual({ method: "totp", code: "654321" });
  });

  it("lets an enrolled user confirm with a recovery code", async () => {
    mocks.reauthenticationStatus.mockResolvedValue(
      status({ methods: ["totp", "recovery"], otpDestination: null }),
    );
    mocks.reauthenticate.mockResolvedValue(confirmed);
    const user = userEvent.setup();
    renderWithQuery(<ReauthenticationHost />);
    let outcome: Promise<boolean> = Promise.resolve(false);
    act(() => {
      outcome = requestReauthentication();
    });

    expect(await screen.findByRole("radio", { name: "Authenticator app" })).toBeChecked();
    expect(screen.queryByRole("radio", { name: "Password" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Recovery code" }));
    await user.type(screen.getByRole("textbox", { name: "Recovery code" }), "ABCDE-23456");
    await user.click(screen.getByRole("button", { name: "Confirm" }));

    expect(await outcome).toBe(true);
    expect(mocks.reauthenticate.mock.calls[0]?.[0]).toEqual({
      method: "recovery",
      code: "abcde23456",
    });
  });

  it("signs out and back in when no other method is available", async () => {
    mocks.reauthenticationStatus.mockResolvedValue(status({ methods: [], otpDestination: null }));
    authMocks.logout.mockResolvedValue(undefined);
    const replace = vi.fn();
    vi.stubGlobal("location", { pathname: "/settings/profile", search: "", replace });
    const user = userEvent.setup();
    renderWithQuery(<ReauthenticationHost />);
    act(() => {
      void requestReauthentication();
    });

    expect(await screen.findByText(/Sign in again to make this change/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Sign in again" }));

    await waitFor(() => {
      expect(replace).toHaveBeenCalledWith(
        "/login?next=%2Fsettings%2Fprofile&reason=reauthenticate",
      );
    });
    expect(authMocks.logout).toHaveBeenCalledTimes(1);
  });

  it("shows a wrong password and resolves no when cancelled", async () => {
    mocks.reauthenticate.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 401,
        code: "invalid_credentials",
        title: "Unauthorized",
        detail: null,
      }),
    );
    const user = userEvent.setup();
    renderWithQuery(<ReauthenticationHost />);
    let outcome: Promise<boolean> = Promise.resolve(true);
    act(() => {
      outcome = requestReauthentication();
    });

    await user.type(await screen.findByLabelText("Current password"), "wrong-password");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The identifier or password is incorrect.",
    );
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(await outcome).toBe(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("phone option note", () => {
  it("explains how phone codes are sent and why they are the weakest option", () => {
    renderWithQuery(<PhoneOptionNote />);

    const note = screen.getByRole("region", { name: "About signing in with a phone number" });
    expect(note).toHaveTextContent("over WhatsApp, never by SMS");
    expect(note).toHaveTextContent("SIM swap");
    expect(note).toHaveTextContent("authenticator app");
  });
});
