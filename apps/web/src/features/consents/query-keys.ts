export const consentKeys = {
  all: ["consents"] as const,
  status: () => [...consentKeys.all, "status"] as const,
};
