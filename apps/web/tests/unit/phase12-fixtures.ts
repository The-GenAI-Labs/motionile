export const USER_ID = "0199aabb-1111-7111-8111-111111111111";
export const GRANT_ID = "0199aabb-2222-7222-8222-222222222222";
export const KEY_ID = "0199aabb-3333-7333-8333-333333333333";
export const REPORT_ID = "0199aabb-4444-7444-8444-444444444444";
export const SHARE_LINK_ID = "0199aabb-5555-7555-8555-555555555555";
export const MESSAGE_ID = "0199aabb-6666-7666-8666-666666666666";
export const SUPPRESSION_ID = "0199aabb-7777-7777-8777-777777777777";
export const CLIENT_PK = "0199aabb-8888-7888-8888-888888888888";
export const JOB_ID = "0199aabb-9999-7999-8999-999999999999";
export const SHARE_SLUG = "abcDEF123456";
export const CONFIRMATION_TOKEN = "tok_abcdefghijklmnop";
export const REQUEST_ID = "req_abc123";

export const publicSettings = (overrides: Record<string, unknown> = {}) => ({
  settings: {
    "integrations.default_daily_credit_limit": 200,
    "integrations.max_daily_credit_limit": 5000,
    "legal.terms_version": "2026-11-04",
    "legal.privacy_version": "2026-11-04",
    ...overrides,
  },
});

export const grant = (overrides: Record<string, unknown> = {}) => ({
  id: GRANT_ID,
  clientName: "Claude",
  clientId: "https://claude.ai/oauth/mcp-oauth-client-metadata",
  clientHost: "claude.ai",
  verified: true,
  scopes: ["catalog:read", "videos:create"],
  dailyCreditLimit: 200,
  connectedAt: "2026-11-01T10:00:00Z",
  lastUsedAt: null,
  expiresAt: "2027-01-30T10:00:00Z",
  ...overrides,
});

export const apiKey = (overrides: Record<string, unknown> = {}) => ({
  id: KEY_ID,
  name: "Nightly script",
  prefix: "mtl_ab12cd",
  scopes: ["videos:read"],
  dailyCreditLimit: null,
  lastUsedAt: null,
  expiresAt: null,
  expired: false,
  createdAt: "2026-11-01T10:00:00Z",
  ...overrides,
});

export const consentRequest = (overrides: Record<string, unknown> = {}) => ({
  requestId: REQUEST_ID,
  client: {
    name: "Test assistant",
    clientId: "client_123",
    clientHost: null,
    redirectHost: "127.0.0.1",
    redirectUri: "http://127.0.0.1/callback",
    verified: false,
    registrationType: "dynamic",
    clientUri: null,
    localhostOnly: true,
  },
  scopes: [
    {
      scope: "catalog:read",
      label: "Browse the catalog",
      description: "Read categories and topics.",
      spendsCredits: false,
      writes: false,
      preselected: true,
    },
    {
      scope: "videos:create",
      label: "Create videos",
      description: "Create, render and revise videos.",
      spendsCredits: true,
      writes: true,
      preselected: true,
    },
  ],
  dailyCreditLimit: { default: 200, maximum: 1000 },
  existingGrant: null,
  expiresAt: "2026-11-05T10:10:00Z",
  ...overrides,
});

export const reportDetail = (overrides: Record<string, unknown> = {}) => ({
  id: REPORT_ID,
  subjectType: "share_link",
  source: "user",
  reason: "violence",
  status: "open",
  action: null,
  subjectUserId: USER_ID,
  shareLinkId: SHARE_LINK_ID,
  jobId: JOB_ID,
  createdAt: "2026-11-04T10:00:00Z",
  handledAt: null,
  details: "Graphic scene at 0:12",
  reporterId: null,
  reporterEmail: "reporter@example.com",
  handledBy: null,
  resolution: null,
  share: {
    shareLinkId: SHARE_LINK_ID,
    slug: SHARE_SLUG,
    url: `https://motionile.test/v/${SHARE_SLUG}`,
    jobId: JOB_ID,
    jobTitle: "How volcanoes erupt",
    voiceId: null,
    voiceIsCloned: false,
    revokedAt: null,
    blockedAt: null,
    blockReason: null,
  },
  owner: {
    id: USER_ID,
    name: "Asha",
    status: "active",
    limitedUntil: null,
    priorReports: 1,
  },
  ...overrides,
});
