export const oauthConsentKeys = {
  all: ["oauth-consent"] as const,
  request: (requestId: string) => [...oauthConsentKeys.all, "request", requestId] as const,
};
