export const mfaKeys = {
  all: ["mfa"] as const,
  status: () => [...mfaKeys.all, "status"] as const,
  secrets: () => [...mfaKeys.all, "secrets"] as const,
  verify: () => [...mfaKeys.secrets(), "verify"] as const,
  setup: () => [...mfaKeys.secrets(), "setup"] as const,
  confirm: () => [...mfaKeys.secrets(), "confirm"] as const,
  regenerate: () => [...mfaKeys.secrets(), "regenerate"] as const,
  disable: () => [...mfaKeys.secrets(), "disable"] as const,
};
