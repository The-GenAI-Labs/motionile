import { encode } from "uqr";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { resetUserMfa } from "@/features/admin/api/admin.api";
import { mfaResetErrorMessage, mfaResetErrorMessages } from "@/features/admin/errors";
import { resetMfaFormSchema } from "@/features/admin/schemas/admin.schema";
import { authErrorMessage } from "@/features/auth/errors";
import {
  confirmTotp,
  disableMfa,
  mfaStatus,
  regenerateRecoveryCodes,
  setupTotp,
  verifyMfa,
} from "@/features/mfa/api/mfa.api";
import { isMfaEnrollmentRequired } from "@/features/mfa/components/mfa-enrollment-watcher";
import { qrModulesPath } from "@/features/mfa/components/totp-qr-code";
import { mfaKeys } from "@/features/mfa/query-keys";
import {
  digitsOnly,
  mfaCodeFormSchema,
  normalizeRecoveryCode,
  recoveryCodesText,
} from "@/features/mfa/schemas/mfa.schema";
import { ApiError } from "@/lib/api/api-error";
import {
  expiredMfaLoginPath,
  isAuthPath,
  MFA_ENROLLMENT_PATH,
  mfaChallengePath,
  safeNextPath,
} from "@/lib/auth/routes";

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiClient: client }));

const USER_ID = "0190a3c4-5b6d-7e8f-9a0b-1c2d3e4f5a6b";
const sessionUser = {
  consentRequired: false,
  contacts: [],
  hasPassword: true,
  id: USER_ID,
  linkedProviders: [],
  name: "Asha",
  permissions: [],
  roles: ["user"],
  status: "active",
};

const problem = (code: string, status = 409) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

beforeEach(() => {
  vi.clearAllMocks();
});

describe("MFA code schemas", () => {
  it("accepts exactly six digits for authenticator codes", () => {
    const schema = mfaCodeFormSchema("totp");
    expect(schema.parse({ code: " 123456 " })).toEqual({ code: "123456" });
    for (const code of ["12345", "1234567", "12345a", ""])
      expect(schema.safeParse({ code }).success).toBe(false);
  });

  it("normalizes recovery codes in any case, with or without separators", () => {
    const schema = mfaCodeFormSchema("recovery");
    expect(schema.parse({ code: "ABCD-EFGH-JK" })).toEqual({ code: "abcdefghjk" });
    expect(schema.parse({ code: "abcd efgh jk" })).toEqual({ code: "abcdefghjk" });
    expect(normalizeRecoveryCode(" Wxyz-2345-67 ")).toBe("wxyz234567");
  });

  it("refuses recovery codes outside the alphabet or with the wrong length", () => {
    const schema = mfaCodeFormSchema("recovery");
    for (const code of ["abcd-efgh-j0", "abcd-efgh-ji", "lllo-abcd-ef", "abcd-efgh", "abcdefghjkm"])
      expect(schema.safeParse({ code }).success).toBe(false);
  });

  it("keeps only digits while typing an authenticator code", () => {
    expect(digitsOnly("12 3-4a5678")).toBe("123456");
  });

  it("writes the recovery codes file with every code on its own line", () => {
    const text = recoveryCodesText(["abcd-efgh-jk", "mnpq-rstu-vw"]);
    expect(text.split("\n")).toEqual(
      expect.arrayContaining(["Motionile recovery codes", "abcd-efgh-jk", "mnpq-rstu-vw"]),
    );
  });

  it("bounds the admin reset reason after trimming", () => {
    expect(resetMfaFormSchema.parse({ reason: "  Lost phone, identity checked  " })).toEqual({
      reason: "Lost phone, identity checked",
    });
    expect(resetMfaFormSchema.safeParse({ reason: "   " }).success).toBe(false);
    expect(resetMfaFormSchema.safeParse({ reason: "a".repeat(501) }).success).toBe(false);
    expect(resetMfaFormSchema.safeParse({ reason: "a".repeat(500) }).success).toBe(true);
  });
});

describe("MFA destinations", () => {
  it.each([
    "https://evil.test/steal",
    "//evil.test",
    "/\\evil.test",
    "\\\\evil.test",
    "/%2F%2Fevil.test",
    "/%5Cevil.test",
    "javascript:alert(1)",
    "/javascript:alert(1)",
    "/dashboard\n//evil.test",
    "evil.test",
    "/login/mfa?next=%2Fdashboard",
    "/login",
    "",
  ])("never leaves the site or loops for %j", (hostile) => {
    expect(safeNextPath(hostile)).toBe("/dashboard");
    expect(mfaChallengePath(hostile)).toBe("/login/mfa?next=%2Fdashboard");
    expect(expiredMfaLoginPath(hostile)).toBe("/login?reason=mfa_expired&next=%2Fdashboard");
  });

  it("keeps a safe relative destination with its query", () => {
    expect(mfaChallengePath("/admin/users?status=active")).toBe(
      "/login/mfa?next=%2Fadmin%2Fusers%3Fstatus%3Dactive",
    );
  });

  it("treats the challenge page as an auth page and links enrolment to the settings section", () => {
    expect(isAuthPath("/login/mfa")).toBe(true);
    expect(isAuthPath("/login/mfa/")).toBe(true);
    expect(MFA_ENROLLMENT_PATH).toBe(
      "/settings/security?mfa=enrollment_required#two-step-verification",
    );
  });
});

describe("MFA api", () => {
  it("verifies a challenge without the session flag and parses the signed-in user", async () => {
    client.post.mockResolvedValue({ status: 200, data: sessionUser });
    await expect(verifyMfa({ code: "abcdefghjk", method: "recovery" })).resolves.toEqual(
      sessionUser,
    );
    expect(client.post).toHaveBeenCalledExactlyOnceWith("/v1/auth/mfa/verify", {
      code: "abcdefghjk",
      method: "recovery",
    });
  });

  it("refuses to send a malformed code", async () => {
    await expect(verifyMfa({ code: "12<3>45" })).rejects.toThrow();
    await expect(confirmTotp({ code: "12345" })).rejects.toThrow();
    expect(client.post).not.toHaveBeenCalled();
  });

  it("reads the status as the signed-in user", async () => {
    const status = {
      enrolled: true,
      required: false,
      recoveryCodesRemaining: 9,
      confirmedAt: "2026-11-14T10:00:00Z",
    };
    client.get.mockResolvedValue({ data: status });
    await expect(mfaStatus()).resolves.toEqual(status);
    expect(client.get).toHaveBeenCalledExactlyOnceWith("/v1/auth/mfa", { authenticated: true });
  });

  it("starts, confirms, regenerates and disables with the session", async () => {
    client.post.mockResolvedValueOnce({
      data: { secret: "JBSWY3DPEHPK3PXP", otpauthUri: "otpauth://totp/Motionile:a***@e.com" },
    });
    await expect(setupTotp()).resolves.toMatchObject({ secret: "JBSWY3DPEHPK3PXP" });
    client.post.mockResolvedValueOnce({ data: { recoveryCodes: ["abcd-efgh-jk"] } });
    await expect(confirmTotp({ code: "123456" })).resolves.toEqual({
      recoveryCodes: ["abcd-efgh-jk"],
    });
    client.post.mockResolvedValueOnce({ data: { recoveryCodes: ["mnpq-rstu-vw"] } });
    await expect(regenerateRecoveryCodes({ code: "654321" })).resolves.toEqual({
      recoveryCodes: ["mnpq-rstu-vw"],
    });
    client.post.mockResolvedValueOnce({ status: 204, data: "" });
    await expect(disableMfa({ code: "654321", method: "totp" })).resolves.toBeUndefined();
    expect(client.post.mock.calls).toEqual([
      ["/v1/auth/mfa/totp/setup", undefined, { authenticated: true }],
      ["/v1/auth/mfa/totp/confirm", { code: "123456" }, { authenticated: true }],
      ["/v1/auth/mfa/recovery-codes", { code: "654321" }, { authenticated: true }],
      ["/v1/auth/mfa/disable", { code: "654321", method: "totp" }, { authenticated: true }],
    ]);
  });

  it("resets another user's factor with a bounded reason", async () => {
    client.post.mockResolvedValue({ status: 204, data: "" });
    await resetUserMfa(USER_ID, { reason: "Lost phone" });
    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      `/v1/admin/users/${USER_ID}/mfa/reset`,
      { reason: "Lost phone" },
      { authenticated: true },
    );
    await expect(resetUserMfa("../roles", { reason: "x" })).rejects.toThrow();
    await expect(resetUserMfa(USER_ID, { reason: "" })).rejects.toThrow();
  });

  it("keeps every secret-bearing mutation under one forgettable key", () => {
    for (const key of [
      mfaKeys.verify(),
      mfaKeys.setup(),
      mfaKeys.confirm(),
      mfaKeys.regenerate(),
      mfaKeys.disable(),
    ])
      expect(key.slice(0, 2)).toEqual(mfaKeys.secrets());
  });
});

describe("MFA messages", () => {
  it.each([
    ["invalid_mfa_code", "That code did not work"],
    ["mfa_required_by_role", "Your role requires two-step verification"],
    ["mfa_setup_required", "Start the setup again"],
    ["mfa_enrollment_required", "Set up two-step verification"],
  ])("explains %s", (code, text) => {
    expect(authErrorMessage(problem(code))).toContain(text);
  });

  it("explains every admin reset refusal, including codes not yet in the contract", () => {
    expect(mfaResetErrorMessage(problem("mfa_self_reset_forbidden"))).toBe(
      mfaResetErrorMessages["mfa_self_reset_forbidden"],
    );
    expect(mfaResetErrorMessage(problem("mfa_reset_forbidden", 403))).toContain(
      "privileges that you do not have",
    );
    expect(mfaResetErrorMessage(problem("mfa_not_enrolled"))).toContain("nothing to reset");
    expect(mfaResetErrorMessage(problem("rate_limited", 429))).toContain("Please wait");
  });

  it("recognizes the enrolment refusal only by its code", () => {
    expect(isMfaEnrollmentRequired(problem("mfa_enrollment_required", 403))).toBe(true);
    expect(isMfaEnrollmentRequired(problem("permission_denied", 403))).toBe(false);
    expect(isMfaEnrollmentRequired(null)).toBe(false);
    expect(isMfaEnrollmentRequired(undefined)).toBe(false);
  });
});

describe("QR code", () => {
  it("draws one square per dark module and nothing for light ones", () => {
    expect(
      qrModulesPath([
        [true, false],
        [false, true],
      ]),
    ).toBe("M0 0h1v1h-1zM1 1h1v1h-1z");
  });

  it("encodes the otpauth address locally", () => {
    const { data } = encode("otpauth://totp/Motionile:a***@e.com?secret=JBSWY3DPEHPK3PXP", {
      ecc: "M",
      border: 4,
    });
    expect(data.length).toBeGreaterThan(21);
    expect(data.every((row) => row.length === data.length)).toBe(true);
  });
});
