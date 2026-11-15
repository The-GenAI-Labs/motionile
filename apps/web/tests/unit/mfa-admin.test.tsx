import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ResetMfaDialog } from "@/features/admin/components/reset-mfa-dialog";
import { UserDetail } from "@/features/admin/components/user-detail";
import { MfaEnrollmentWatcher } from "@/features/mfa/components/mfa-enrollment-watcher";
import { ApiError } from "@/lib/api/api-error";
import { MFA_ENROLLMENT_PATH } from "@/lib/auth/routes";

import { makeTestQueryClient, renderWithQuery } from "./render-with-query";

const ADMIN_ID = "0190a3c4-5b6d-7e8f-9a0b-1c2d3e4f5a6b";
const TARGET_ID = "0190a3c4-5b6d-7e8f-9a0b-1c2d3e4f5a6c";

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  resetUserMfa: vi.fn(),
  adminUser: vi.fn(),
  roles: vi.fn(),
  currentUser: vi.fn(),
  mfaStatus: vi.fn(),
  toast: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("sonner", () => ({ toast: { success: mocks.toast } }));
vi.mock("@/features/admin/api/admin.api", () => ({
  resetUserMfa: mocks.resetUserMfa,
  adminUser: mocks.adminUser,
  roles: mocks.roles,
}));
vi.mock("@/features/auth/api/auth.api", () => ({ currentUser: mocks.currentUser }));
vi.mock("@/features/mfa/api/mfa.api", () => ({ mfaStatus: mocks.mfaStatus }));

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

const me = (permissions: string[]) => ({
  consentRequired: false,
  contacts: [],
  hasPassword: true,
  id: ADMIN_ID,
  linkedProviders: [],
  name: "Admin",
  permissions,
  roles: ["super_admin"],
  status: "active",
});

const detail = (id: string, mfaEnrolled = true) => ({
  activeSessionCount: 2,
  mfaEnrolled,
  avatarUrl: null,
  consentRequired: false,
  contacts: [],
  createdAt: "2026-11-01T10:00:00Z",
  id,
  locale: "en-IN",
  name: "Ravi",
  notices: [],
  recentAudit: [],
  roles: ["user"],
  status: "active",
});

beforeEach(() => {
  vi.clearAllMocks();
  mocks.roles.mockResolvedValue({ roles: [], permissions: [] });
  mocks.currentUser.mockResolvedValue(me(["users.read", "users.manage"]));
});

const openReset = async () => {
  await userEvent.click(await screen.findByRole("button", { name: "Reset MFA" }));
  return screen.findByRole("dialog", { name: "Reset two-step verification?" });
};

describe("admin MFA reset", () => {
  it("requires a reason and resets with it", async () => {
    mocks.resetUserMfa.mockResolvedValue(undefined);
    renderWithQuery(<ResetMfaDialog userId={TARGET_ID} />);
    const dialog = await openReset();
    await userEvent.click(within(dialog).getByRole("button", { name: "Reset MFA" }));
    expect(await within(dialog).findByText("Enter the reason for this reset.")).toBeVisible();
    expect(mocks.resetUserMfa).not.toHaveBeenCalled();
    const reason = within(dialog).getByRole("textbox", { name: "Reason" });
    expect(reason).toHaveAttribute("aria-invalid", "true");
    await userEvent.type(reason, "  Lost phone, identity confirmed by support  ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reset MFA" }));
    await waitFor(() => {
      expect(mocks.resetUserMfa).toHaveBeenCalledWith(TARGET_ID, {
        reason: "Lost phone, identity confirmed by support",
      });
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(mocks.toast).toHaveBeenCalledWith(
      "Two-step verification was reset and the user was signed out.",
    );
  });

  it.each([
    ["mfa_self_reset_forbidden", 409, "You cannot reset your own two-step verification"],
    ["mfa_reset_forbidden", 403, "privileges that you do not have"],
    ["mfa_not_enrolled", 409, "nothing to reset"],
  ])("explains %s and keeps the dialog open", async (code, status, text) => {
    mocks.resetUserMfa.mockRejectedValue(problem(code, status));
    renderWithQuery(<ResetMfaDialog userId={TARGET_ID} />);
    const dialog = await openReset();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Reason" }), "Support case");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reset MFA" }));
    expect(await within(dialog).findByText(new RegExp(text))).toBeVisible();
    expect(screen.getByRole("dialog")).toBeVisible();
  });

  it("offers the reset on another user's page only", async () => {
    mocks.adminUser.mockImplementation((id: string) => Promise.resolve(detail(id)));
    const { unmount } = renderWithQuery(<UserDetail userId={TARGET_ID} />);
    expect(await screen.findByRole("button", { name: "Reset MFA" })).toBeVisible();
    unmount();
    renderWithQuery(<UserDetail userId={ADMIN_ID} />);
    expect(await screen.findByRole("button", { name: "Force sign-out" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Reset MFA" })).not.toBeInTheDocument();
  });

  it("hides the reset for a user without two-step verification", async () => {
    mocks.adminUser.mockResolvedValue(detail(TARGET_ID, false));
    renderWithQuery(<UserDetail userId={TARGET_ID} />);
    expect(await screen.findByRole("button", { name: "Force sign-out" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Reset MFA" })).not.toBeInTheDocument();
  });

  it("hides the reset on your own enrolled user", async () => {
    mocks.adminUser.mockResolvedValue(detail(ADMIN_ID, true));
    renderWithQuery(<UserDetail userId={ADMIN_ID} />);
    expect(await screen.findByRole("button", { name: "Force sign-out" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Reset MFA" })).not.toBeInTheDocument();
  });

  it("hides the reset without users.manage", async () => {
    mocks.currentUser.mockResolvedValue(me(["users.read"]));
    mocks.adminUser.mockResolvedValue(detail(TARGET_ID));
    renderWithQuery(<UserDetail userId={TARGET_ID} />);
    expect(await screen.findByRole("button", { name: "Force sign-out" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Reset MFA" })).not.toBeInTheDocument();
  });
});

describe("admin enrolment watcher", () => {
  it("sends an admin who must enrol to the security settings", async () => {
    mocks.mfaStatus.mockResolvedValue({
      enrolled: false,
      required: true,
      recoveryCodesRemaining: 0,
      confirmedAt: null,
    });
    renderWithQuery(<MfaEnrollmentWatcher />);
    await waitFor(() => {
      expect(mocks.replace).toHaveBeenCalledWith(MFA_ENROLLMENT_PATH);
    });
  });

  it("follows an mfa_enrollment_required refusal from any admin query or action", async () => {
    mocks.mfaStatus.mockResolvedValue({
      enrolled: true,
      required: true,
      recoveryCodesRemaining: 10,
      confirmedAt: "2026-11-14T10:00:00Z",
    });
    const client = makeTestQueryClient();
    renderWithQuery(<MfaEnrollmentWatcher />, client);
    await waitFor(() => {
      expect(mocks.mfaStatus).toHaveBeenCalled();
    });
    expect(mocks.replace).not.toHaveBeenCalled();
    await client
      .query({
        queryKey: ["admin", "users"],
        queryFn: () => Promise.reject(problem("mfa_enrollment_required", 403)),
      })
      .catch(() => undefined);
    await waitFor(() => {
      expect(mocks.replace).toHaveBeenCalledWith(MFA_ENROLLMENT_PATH);
    });
    mocks.replace.mockClear();
    await client
      .getMutationCache()
      .build(client, {
        mutationFn: () => Promise.reject(problem("mfa_enrollment_required", 403)),
      })
      .execute(undefined)
      .catch(() => undefined);
    await waitFor(() => {
      expect(mocks.replace).toHaveBeenCalledWith(MFA_ENROLLMENT_PATH);
    });
  });

  it("ignores other refusals", async () => {
    mocks.mfaStatus.mockResolvedValue({
      enrolled: false,
      required: false,
      recoveryCodesRemaining: 0,
      confirmedAt: null,
    });
    const client = makeTestQueryClient();
    renderWithQuery(<MfaEnrollmentWatcher />, client);
    await client
      .query({
        queryKey: ["admin", "roles"],
        queryFn: () => Promise.reject(problem("permission_denied", 403)),
      })
      .catch(() => undefined);
    await waitFor(() => {
      expect(mocks.mfaStatus).toHaveBeenCalled();
    });
    expect(mocks.replace).not.toHaveBeenCalled();
  });
});
