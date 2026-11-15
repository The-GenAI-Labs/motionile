import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import MfaPage, { metadata } from "@/app/(auth)/login/mfa/page";
import { LoginForm } from "@/features/auth/components/login-form";
import { VerifyForm } from "@/features/auth/components/verify-form";
import { MfaChallengeForm } from "@/features/mfa/components/mfa-challenge-form";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  push: vi.fn(),
  refresh: vi.fn(),
  search: { current: "" },
  verifyMfa: vi.fn(),
  login: vi.fn(),
  verify: vi.fn(),
  verifyOtp: vi.fn(),
  broadcast: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: mocks.push, refresh: mocks.refresh }),
  useSearchParams: () => new URLSearchParams(mocks.search.current),
}));
vi.mock("@/features/mfa/api/mfa.api", () => ({ verifyMfa: mocks.verifyMfa }));
vi.mock("@/features/auth/api/auth.api", () => ({
  login: mocks.login,
  verify: mocks.verify,
  verifyOtp: mocks.verifyOtp,
  requestOtp: vi.fn(),
  resendCode: vi.fn(),
}));
vi.mock("@/lib/auth/broadcast", () => ({ broadcastAuth: mocks.broadcast }));
vi.mock("@/components/shared/turnstile-field", () => ({
  TurnstileField: ({ onToken }: { onToken: (token: string) => void }) => (
    <button
      type="button"
      onClick={() => {
        onToken("turnstile-token");
      }}
    >
      Pass security check
    </button>
  ),
}));
vi.mock("@/features/auth/components/oauth-buttons", () => ({ OAuthButtons: () => null }));

const USER = {
  consentRequired: false,
  contacts: [],
  hasPassword: true,
  id: "0190a3c4-5b6d-7e8f-9a0b-1c2d3e4f5a6b",
  linkedProviders: [],
  name: "Asha",
  permissions: [],
  roles: ["user"],
  status: "active",
};

const problem = (code: string, status: number, retryAfterSeconds: number | null = null) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null, retryAfterSeconds });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.search.current = "next=%2Fsettings%2Fsecurity";
});

describe("MFA challenge page", () => {
  it("signs in with an authenticator code and returns to the destination", async () => {
    mocks.verifyMfa.mockResolvedValue(USER);
    const { client } = renderWithQuery(<MfaChallengeForm supportEmail="support@motionile.test" />);
    expect(screen.getByRole("heading", { level: 1, name: "Two-step verification" })).toBeVisible();
    const input = screen.getByRole("textbox", { name: "Authentication code" });
    expect(input).toHaveAttribute("inputmode", "numeric");
    expect(input).toHaveAttribute("autocomplete", "one-time-code");
    await userEvent.type(input, "12a34 56");
    expect(input).toHaveValue("123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify and sign in" }));
    await waitFor(() => {
      expect(mocks.replace).toHaveBeenCalledWith("/settings/security");
    });
    expect(mocks.verifyMfa.mock.calls[0]?.[0]).toEqual({ code: "123456", method: "totp" });
    expect(mocks.broadcast).toHaveBeenCalledWith("signed-in");
    expect(client.getMutationCache().getAll()).toHaveLength(0);
  });

  it.each([
    "https%3A%2F%2Fevil.test",
    "%2F%2Fevil.test",
    "%2F%5Cevil.test",
    "javascript%3Aalert(1)",
    "%2Flogin%2Fmfa",
  ])("re-validates a hostile destination %s", async (next) => {
    mocks.search.current = `next=${next}`;
    mocks.verifyMfa.mockResolvedValue(USER);
    renderWithQuery(<MfaChallengeForm supportEmail="support@motionile.test" />);
    await userEvent.type(screen.getByRole("textbox", { name: "Authentication code" }), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify and sign in" }));
    await waitFor(() => {
      expect(mocks.replace).toHaveBeenCalledWith("/dashboard");
    });
    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute(
      "href",
      "/login?next=%2Fdashboard",
    );
  });

  it("switches to a recovery code and sends it normalized", async () => {
    mocks.verifyMfa.mockResolvedValue(USER);
    renderWithQuery(<MfaChallengeForm supportEmail="support@motionile.test" />);
    await userEvent.click(screen.getByRole("button", { name: "Use a recovery code" }));
    const input = screen.getByRole("textbox", { name: "Recovery code" });
    await waitFor(() => {
      expect(input).toHaveFocus();
    });
    expect(input).toHaveAttribute("autocomplete", "off");
    await userEvent.type(input, "ABCD-EFGH-JK{Enter}");
    await waitFor(() => {
      expect(mocks.verifyMfa.mock.calls[0]?.[0]).toEqual({
        code: "abcdefghjk",
        method: "recovery",
      });
    });
    expect(screen.getByRole("button", { name: "Use your authenticator app" })).toBeVisible();
  });

  it("validates the code before calling the server", async () => {
    renderWithQuery(<MfaChallengeForm supportEmail="support@motionile.test" />);
    await userEvent.type(screen.getByRole("textbox", { name: "Authentication code" }), "123");
    await userEvent.click(screen.getByRole("button", { name: "Verify and sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter all six digits");
    expect(mocks.verifyMfa).not.toHaveBeenCalled();
  });

  it("announces a wrong code, clears the field and keeps the user on the page", async () => {
    mocks.verifyMfa.mockRejectedValue(problem("invalid_mfa_code", 401));
    renderWithQuery(<MfaChallengeForm supportEmail="support@motionile.test" />);
    const input = screen.getByRole("textbox", { name: "Authentication code" });
    await userEvent.type(input, "654321{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("That code did not work");
    expect(input).toHaveValue("");
    expect(mocks.replace).not.toHaveBeenCalled();
  });

  it("waits out the rate limit", async () => {
    mocks.verifyMfa.mockRejectedValue(problem("rate_limited", 429, 30));
    renderWithQuery(<MfaChallengeForm supportEmail="support@motionile.test" />);
    await userEvent.type(screen.getByRole("textbox", { name: "Authentication code" }), "654321");
    await userEvent.click(screen.getByRole("button", { name: "Verify and sign in" }));
    expect(await screen.findByRole("button", { name: /Try again in \d+s/ })).toBeDisabled();
  });

  it.each(["invalid_challenge", "unauthenticated"])(
    "sends an expired ticket (%s) back to sign-in with a message",
    async (code) => {
      mocks.verifyMfa.mockRejectedValue(problem(code, 401));
      renderWithQuery(<MfaChallengeForm supportEmail="support@motionile.test" />);
      await userEvent.type(screen.getByRole("textbox", { name: "Authentication code" }), "654321");
      await userEvent.click(screen.getByRole("button", { name: "Verify and sign in" }));
      await waitFor(() => {
        expect(mocks.replace).toHaveBeenCalledWith(
          "/login?reason=mfa_expired&next=%2Fsettings%2Fsecurity",
        );
      });
    },
  );
});

describe("MFA challenge page metadata", () => {
  it("has a unique description, a canonical address and stays out of search", () => {
    expect(metadata.title).toBe("Two-step verification");
    expect(metadata.description).toContain("authenticator app or a recovery code");
    expect(metadata.alternates?.canonical).toBe("https://motionile.test/login/mfa");
    expect(metadata.robots).toEqual({ index: false, follow: false });
    expect(metadata.openGraph).toMatchObject({ url: "https://motionile.test/login/mfa" });
  });

  it("renders the challenge", async () => {
    renderWithQuery(<MfaPage />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Two-step verification" }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Contact support" })).toHaveAttribute(
      "href",
      "mailto:support@motionile.com",
    );
  });
});

describe("first factor forms", () => {
  it("routes a password sign-in that needs a second factor to the challenge", async () => {
    mocks.login.mockRejectedValue(problem("mfa_required", 403));
    renderWithQuery(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email or phone"), "asha@example.com");
    await userEvent.type(
      screen.getByLabelText("Password", { selector: "#password" }),
      "safe-password-123",
    );
    await userEvent.click(screen.getByRole("button", { name: "Pass security check" }));
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(mocks.push).toHaveBeenCalledWith("/login/mfa?next=%2Fsettings%2Fsecurity");
    });
    expect(mocks.replace).not.toHaveBeenCalled();
  });

  it("explains an expired second step on the login page", () => {
    mocks.search.current = "reason=mfa_expired&next=%2Fdashboard";
    renderWithQuery(<LoginForm />);
    expect(screen.getByRole("status")).toHaveTextContent("Your two-step verification expired");
  });

  it.each([
    ["one-time code", "purpose=otp&next=%2Flibrary", mocks.verifyOtp],
    ["contact verification", "next=%2Flibrary", mocks.verify],
  ])("routes a %s sign-in that needs a second factor to the challenge", async (_, search, call) => {
    mocks.search.current = search;
    call.mockRejectedValue(problem("mfa_required", 403));
    renderWithQuery(<VerifyForm />);
    await userEvent.click(screen.getByRole("textbox", { name: "Digit 1" }));
    await userEvent.paste("123456");
    await waitFor(() => {
      expect(mocks.replace).toHaveBeenCalledWith("/login/mfa?next=%2Flibrary");
    });
  });
});
