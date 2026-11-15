import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MfaSettings } from "@/features/mfa/components/mfa-settings";
import { mfaKeys } from "@/features/mfa/query-keys";
import type { MfaStatus } from "@/features/mfa/types/mfa.types";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";

const mocks = vi.hoisted(() => ({
  mfaStatus: vi.fn(),
  setupTotp: vi.fn(),
  confirmTotp: vi.fn(),
  regenerateRecoveryCodes: vi.fn(),
  disableMfa: vi.fn(),
  download: vi.fn(),
  copy: vi.fn(),
}));

vi.mock("@/features/mfa/api/mfa.api", () => ({
  mfaStatus: mocks.mfaStatus,
  setupTotp: mocks.setupTotp,
  confirmTotp: mocks.confirmTotp,
  regenerateRecoveryCodes: mocks.regenerateRecoveryCodes,
  disableMfa: mocks.disableMfa,
  verifyMfa: vi.fn(),
}));
vi.mock("@/features/mfa/components/lazy-totp-qr-code", async () => {
  const { TotpQrCode } = await import("@/features/mfa/components/totp-qr-code");
  return { LazyTotpQrCode: TotpQrCode };
});
vi.mock("@/lib/utils/download", () => ({ downloadTextFile: mocks.download }));
vi.mock("@/features/share-kit/clipboard", () => ({ copyText: mocks.copy }));

const SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP";
const CODES = ["abcd-efgh-jk", "mnpq-rstu-vw", "2345-6789-ab"];

const status = (overrides: Partial<MfaStatus> = {}): MfaStatus => ({
  enrolled: false,
  required: false,
  recoveryCodesRemaining: 0,
  confirmedAt: null,
  ...overrides,
});

const enrolled = (overrides: Partial<MfaStatus> = {}) =>
  status({
    enrolled: true,
    recoveryCodesRemaining: 10,
    confirmedAt: "2026-11-14T10:00:00Z",
    ...overrides,
  });

const problem = (code: string, status = 409) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

const secretsInCache = (client: ReturnType<typeof renderWithQuery>["client"]) =>
  client.getMutationCache().findAll({ mutationKey: mfaKeys.secrets() });

const storedText = (storage: Storage) =>
  Array.from({ length: storage.length }, (_, index) => {
    const key = storage.key(index) ?? "";
    return `${key}=${storage.getItem(key) ?? ""}`;
  }).join("\n");

beforeEach(() => {
  vi.clearAllMocks();
  mocks.copy.mockResolvedValue(true);
});

describe("two-step verification settings", () => {
  it("enrols with the QR code or the key, then shows the recovery codes once", async () => {
    mocks.mfaStatus.mockResolvedValueOnce(status()).mockResolvedValue(enrolled());
    mocks.setupTotp.mockResolvedValue({
      secret: SECRET,
      otpauthUri: `otpauth://totp/Motionile:a***@example.com?secret=${SECRET}&issuer=Motionile`,
    });
    mocks.confirmTotp.mockResolvedValue({ recoveryCodes: CODES });
    const { client, unmount } = renderWithQuery(<MfaSettings />);
    const section = await screen.findByRole("region", { name: "Two-step verification" });
    expect(within(section).getByText(/Two-step verification is off/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Set up two-step verification" }));

    expect(
      await screen.findByRole("img", { name: "QR code to scan with your authenticator app" }),
    ).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Setup key" })).toHaveValue(SECRET);
    expect(screen.getByRole("heading", { name: "Set up your authenticator app" })).toHaveFocus();

    await userEvent.type(screen.getByRole("textbox", { name: "Authentication code" }), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Turn on two-step verification" }));

    const list = await screen.findByRole("list", { name: "Recovery codes" });
    expect(
      within(list)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(CODES);
    expect(mocks.confirmTotp.mock.calls[0]?.[0]).toEqual({ code: "123456" });
    expect(screen.queryByRole("textbox", { name: "Setup key" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Copy codes" }));
    expect(mocks.copy).toHaveBeenCalledWith(CODES.join("\n"));
    expect(await screen.findByText("Recovery codes copied to the clipboard.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Download codes" }));
    expect(mocks.download).toHaveBeenCalledWith(
      "motionile-recovery-codes.txt",
      expect.stringContaining("mnpq-rstu-vw"),
      "text/plain",
    );

    const done = screen.getByRole("button", { name: "Done" });
    expect(done).toBeDisabled();
    await userEvent.click(
      screen.getByRole("checkbox", { name: "I saved my recovery codes somewhere safe" }),
    );
    await userEvent.click(done);

    expect(await screen.findByText("Recovery codes left")).toBeVisible();
    expect(screen.queryByRole("list", { name: "Recovery codes" })).not.toBeInTheDocument();
    await waitFor(() => {
      expect(secretsInCache(client)).toHaveLength(0);
    });
    unmount();
  });

  it("forgets the key and the codes when the user leaves the page", async () => {
    mocks.mfaStatus.mockResolvedValue(status());
    mocks.setupTotp.mockResolvedValue({ secret: SECRET, otpauthUri: "otpauth://totp/Motionile:x" });
    const { client, unmount } = renderWithQuery(<MfaSettings />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Set up two-step verification" }),
    );
    await screen.findByRole("textbox", { name: "Setup key" });
    expect(secretsInCache(client)).toHaveLength(1);
    unmount();
    expect(secretsInCache(client)).toHaveLength(0);
    expect(
      JSON.stringify(
        client
          .getQueryCache()
          .getAll()
          .map((query) => query.state.data),
      ),
    ).not.toContain(SECRET);
    expect(storedText(localStorage)).not.toContain(SECRET);
    expect(storedText(sessionStorage)).not.toContain(SECRET);
  });

  it("cancels the setup and offers a new key when the setup expired", async () => {
    mocks.mfaStatus.mockResolvedValue(status());
    mocks.setupTotp.mockResolvedValue({ secret: SECRET, otpauthUri: "otpauth://totp/Motionile:x" });
    mocks.confirmTotp.mockRejectedValue(problem("mfa_setup_required"));
    renderWithQuery(<MfaSettings />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Set up two-step verification" }),
    );
    await userEvent.type(
      await screen.findByRole("textbox", { name: "Authentication code" }),
      "123456{Enter}",
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("Start the setup again");
    await userEvent.click(screen.getByRole("button", { name: "Get a new key" }));
    await waitFor(() => {
      expect(mocks.setupTotp).toHaveBeenCalledTimes(2);
    });
    await userEvent.click(await screen.findByRole("button", { name: "Cancel setup" }));
    expect(
      await screen.findByRole("button", { name: "Set up two-step verification" }),
    ).toBeVisible();
  });

  it("explains that an admin role requires enrolment", async () => {
    mocks.mfaStatus.mockResolvedValue(status({ required: true }));
    renderWithQuery(<MfaSettings enrollmentRequired />);
    expect(await screen.findByText("Your role requires two-step verification.")).toBeVisible();
    expect(screen.getByText(/admin pages and actions stay locked/)).toBeVisible();
  });

  it("points an enrolled admin sent from the console back to it", async () => {
    mocks.mfaStatus.mockResolvedValue(enrolled({ required: true }));
    renderWithQuery(<MfaSettings enrollmentRequired />);
    expect(await screen.findByRole("link", { name: "Go to the admin console" })).toHaveAttribute(
      "href",
      "/admin",
    );
  });

  it("regenerates recovery codes with an authenticator code", async () => {
    mocks.mfaStatus.mockResolvedValue(enrolled({ recoveryCodesRemaining: 2 }));
    mocks.regenerateRecoveryCodes.mockResolvedValue({ recoveryCodes: CODES });
    renderWithQuery(<MfaSettings />);
    expect(await screen.findByText(/running low on recovery codes/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Create new recovery codes" }));
    const dialog = await screen.findByRole("dialog", { name: "Create new recovery codes?" });
    expect(
      within(dialog).queryByRole("button", { name: "Use a recovery code instead" }),
    ).not.toBeInTheDocument();
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Authentication code" }),
      "246810",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Create new codes" }));
    expect(await screen.findByRole("heading", { name: "Your new recovery codes" })).toBeVisible();
    expect(mocks.regenerateRecoveryCodes.mock.calls[0]?.[0]).toEqual({ code: "246810" });
  });

  it("keeps the dialog open and announces a wrong code", async () => {
    mocks.mfaStatus.mockResolvedValue(enrolled());
    mocks.regenerateRecoveryCodes.mockRejectedValue(problem("invalid_mfa_code", 401));
    renderWithQuery(<MfaSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Create new recovery codes" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Authentication code" }),
      "246810{Enter}",
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("That code did not work");
  });

  it("turns off two-step verification with a recovery code", async () => {
    mocks.mfaStatus.mockResolvedValueOnce(enrolled()).mockResolvedValue(status());
    mocks.disableMfa.mockResolvedValue(undefined);
    renderWithQuery(<MfaSettings />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Turn off two-step verification" }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Turn off two-step verification?" });
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Use a recovery code instead" }),
    );
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Recovery code" }),
      "ABCD EFGH JK",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn off" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Two-step verification is now off.",
    );
    expect(mocks.disableMfa.mock.calls[0]?.[0]).toEqual({ code: "abcdefghjk", method: "recovery" });
  });

  it("hides turning off when a role requires it", async () => {
    mocks.mfaStatus.mockResolvedValue(enrolled({ required: true }));
    renderWithQuery(<MfaSettings />);
    expect(await screen.findByText(/so it cannot be turned off/)).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Turn off two-step verification" }),
    ).not.toBeInTheDocument();
  });

  it("refreshes the status when the server says the role requires it", async () => {
    mocks.mfaStatus
      .mockResolvedValueOnce(enrolled())
      .mockResolvedValue(enrolled({ required: true }));
    mocks.disableMfa.mockRejectedValue(problem("mfa_required_by_role"));
    renderWithQuery(<MfaSettings />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Turn off two-step verification" }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Authentication code" }),
      "135790{Enter}",
    );
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(screen.getByText(/so it cannot be turned off/)).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Turn off two-step verification" }),
    ).not.toBeInTheDocument();
    expect(mocks.mfaStatus).toHaveBeenCalledTimes(2);
  });

  it("offers a retry when the status cannot be loaded", async () => {
    mocks.mfaStatus
      .mockRejectedValueOnce(problem("service_unavailable", 503))
      .mockResolvedValue(status());
    renderWithQuery(<MfaSettings />);
    expect(await screen.findByRole("alert")).toHaveTextContent("temporarily unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("button", { name: "Set up two-step verification" }),
    ).toBeVisible();
  });
});
