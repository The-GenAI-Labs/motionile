import { execFile } from "node:child_process";
import { createHmac, randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

import { type APIRequestContext, type APIResponse, expect } from "@playwright/test";

import { Creator, EventStream } from "./generation.js";
import type { Caller } from "./workspace-api.js";

export const FAKE_PLATFORM_ORIGIN = "https://fake-platform.example";
export const FACEBOOK_APP_SECRET =
  process.env["PUBLISHING_FACEBOOK_APP_SECRET"] ?? "motionile-dev-facebook-app-secret";
export const THREADS_APP_SECRET =
  process.env["PUBLISHING_THREADS_APP_SECRET"] ?? "motionile-dev-threads-app-secret";
export const PUBLISH_TIMEOUT_MS = 120000;
export const RETRY_WAIT_SECONDS = 4;

export const OAUTH_PLATFORMS = [
  "youtube",
  "blogger",
  "linkedin",
  "instagram",
  "facebook",
  "threads",
  "x",
  "tiktok",
] as const;
export const KEY_PLATFORMS = ["devto", "hashnode", "wordpress", "ghost"] as const;
export const ALL_PLATFORMS = [...OAUTH_PLATFORMS, ...KEY_PLATFORMS] as const;
export type Platform = (typeof ALL_PLATFORMS)[number];

export type FailureKind =
  "transient" | "auth" | "rate_limited" | "validation" | "rejected" | "timeout";
export type Stage =
  | "connect"
  | "refresh"
  | "validate"
  | "limits"
  | "prepare"
  | "upload"
  | "publish"
  | "fetch_status"
  | "revoke";
export type TargetStatus =
  "pending" | "uploading" | "publishing" | "published" | "failed" | "unknown" | "cancelled";

export interface Problem {
  type: string;
  title: string;
  status: number;
  code: string;
  detail?: string;
}

export interface AccountRecord {
  id: string;
  platform: Platform;
  accountType: string | null;
  externalAccountId: string;
  handle: string | null;
  displayName: string | null;
  avatarUrl: string | null;
  scopes: string[];
  status: string;
  tokenExpiresAt: string | null;
  lastValidatedAt: string | null;
  lastError: string | null;
}

export interface SeededAccount {
  id: string;
  platform: Platform;
  externalAccountId: string;
  handle: string | null;
  status: string;
  credentialMarkers: string[];
}

export interface TargetRecord {
  id: string;
  accountId: string;
  platform: Platform;
  aspect: string;
  title: string | null;
  caption: string | null;
  hashtags: string[];
  settings: Record<string, unknown>;
  dependsOn: string[];
  status: TargetStatus;
  externalPostId: string | null;
  externalUrl: string | null;
  attempts: number;
  lastError: string | null;
  lastErrorCode: string | null;
  errorClass: string | null;
  nextAttemptAt: string | null;
  unknownSince: string | null;
  resolution: string | null;
  creditsReserved: number;
  creditsCharged: number;
}

export interface PublicationRecord {
  id: string;
  jobId: string;
  status: string;
  masterCaption: string | null;
  scheduledAt: string | null;
  timezone: string;
  summary: {
    total: number;
    pending: number;
    inFlight: number;
    published: number;
    failed: number;
    unknown: number;
    cancelled: number;
    creditsReserved: number;
    creditsCharged: number;
  };
  targets: TargetRecord[];
}

export interface PublicationPage {
  items: { id: string; status: string; platforms: Platform[] }[];
  nextCursor: string | null;
}

export interface RecordedCall {
  stage: Stage;
  platform: Platform;
  accountId: string | null;
  failed: boolean;
  targetId: string | null;
  title: string | null;
  caption: string | null;
  hashtags: string[];
  settings: Record<string, unknown>;
  embedUrl: string | null;
  canonicalUrl: string | null;
  hasArticle: boolean;
  articleText: string | null;
  videoWidth: number | null;
  videoHeight: number | null;
  videoPulledByUrl: boolean;
}

export interface TargetInput {
  accountId: string;
  aspect?: string;
  title?: string;
  caption?: string;
  hashtags?: string[];
  settings?: Record<string, unknown>;
  article?: Record<string, unknown>;
}

const REQUIRED_SETTINGS: Record<Platform, Record<string, unknown>> = {
  youtube: { privacy_status: "private", made_for_kids: false, category_id: "27" },
  blogger: {},
  linkedin: { visibility: "PUBLIC" },
  instagram: {},
  facebook: {},
  threads: {},
  x: {},
  tiktok: {
    privacy_level: "SELF_ONLY",
    disable_comment: false,
    disable_duet: false,
    disable_stitch: false,
    brand_content_toggle: false,
    brand_organic_toggle: false,
  },
  devto: { status: "draft" },
  hashnode: { status: "draft" },
  wordpress: { status: "draft" },
  ghost: { status: "draft" },
};

const KEY_FIELDS: Record<
  (typeof KEY_PLATFORMS)[number],
  (secret: string) => Record<string, string>
> = {
  devto: (secret) => ({ api_key: secret }),
  hashnode: (secret) => ({ api_key: secret }),
  wordpress: (secret) => ({
    site_url: "https://blog.example.com",
    username: "editor",
    application_password: secret,
  }),
  ghost: (secret) => ({ site_url: "https://magazine.example.com", admin_api_key: secret }),
};

const run = promisify(execFile);
const repositoryRoot = fileURLToPath(new URL("../../", import.meta.url));
const LOG_TIMEOUT_MS = 120000;
const LOG_BUFFER_BYTES = 256 * 1024 * 1024;

export function keyCredentials(
  platform: (typeof KEY_PLATFORMS)[number],
  secret: string,
): Record<string, string> {
  return KEY_FIELDS[platform](secret);
}

export function fakeTokensFor(secret: string): string[] {
  return [`fake-access-${secret}`, `fake-refresh-${secret}`];
}

const PLATFORM_ASPECTS: Record<Platform, string> = {
  youtube: "16:9",
  blogger: "16:9",
  linkedin: "16:9",
  instagram: "9:16",
  facebook: "9:16",
  threads: "9:16",
  x: "16:9",
  tiktok: "9:16",
  devto: "16:9",
  hashnode: "16:9",
  wordpress: "16:9",
  ghost: "16:9",
};

export function targetFor(
  account: { id: string; platform: Platform },
  overrides: Partial<TargetInput> = {},
): TargetInput {
  return {
    accountId: account.id,
    aspect: PLATFORM_ASPECTS[account.platform],
    title: `Motionile on ${account.platform}`,
    caption: `A short explainer for ${account.platform}.`,
    hashtags: ["motionile"],
    settings: { ...REQUIRED_SETTINGS[account.platform] },
    ...overrides,
  };
}

export function signedRequest(secret: string, payload: Record<string, unknown>): string {
  const body = Buffer.from(
    JSON.stringify({
      algorithm: "HMAC-SHA256",
      issued_at: Math.floor(Date.now() / 1000),
      ...payload,
    }),
  ).toString("base64url");
  const signature = createHmac("sha256", secret).update(body).digest().toString("base64url");
  return `${signature}.${body}`;
}

export async function stackLogs(
  services: readonly string[] = ["api", "worker-default"],
): Promise<string> {
  const { stdout, stderr } = await run(
    "docker",
    [
      "compose",
      "-f",
      "deploy/compose.yml",
      "-f",
      "deploy/compose.dev.yml",
      "logs",
      "--no-color",
      ...services,
    ],
    { cwd: repositoryRoot, timeout: LOG_TIMEOUT_MS, maxBuffer: LOG_BUFFER_BYTES },
  );
  return `${stdout}\n${stderr}`;
}

export function fragmentsIn(value: unknown, fragments: readonly string[]): string[] {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return fragments.filter((fragment) => fragment !== "" && text.includes(fragment));
}

export function expectNoProblemDetails(problem: Problem, code: string): void {
  expect(problem.code).toBe(code);
  expect(problem.type).toBe(`urn:motionile:problem:${code}`);
}

export class PublishingApi {
  constructor(readonly caller: Caller) {}

  async json<Body>(response: APIResponse, status: number): Promise<Body> {
    expect(response.status(), await response.text()).toBe(status);
    return (await response.json()) as Body;
  }

  async enable(
    platforms: readonly Platform[],
    limits: {
      rateLimitPerHour?: number;
      rateLimitPerDay?: number;
      accountLimitPerDay?: number;
    } = {},
  ): Promise<void> {
    await this.json(
      await this.caller.call("POST", "/v1/_test/publishing/platforms", {
        platforms: [...platforms],
        ...limits,
      }),
      200,
    );
  }

  async seedAccount(
    platform: Platform,
    options: {
      externalAccountId?: string;
      handle?: string;
      displayName?: string;
      status?: string;
      providerUserId?: string;
    } = {},
  ): Promise<SeededAccount> {
    return this.json<SeededAccount>(
      await this.caller.call("POST", "/v1/_test/publishing/accounts", { platform, ...options }),
      201,
    );
  }

  async seedJob(aspects: readonly string[] = ["16:9", "9:16", "1:1"]): Promise<string> {
    const seeded = await this.json<{ jobId: string }>(
      await this.caller.call("POST", "/v1/_test/publishing/jobs", { aspects: [...aspects] }),
      201,
    );
    return seeded.jobId;
  }

  async credentialsStored(accountId: string): Promise<boolean> {
    const body = await this.json<{ stored: boolean }>(
      await this.caller.call("GET", `/v1/_test/publishing/accounts/${accountId}/credentials`),
      200,
    );
    return body.stored;
  }

  async queueFailures(
    platform: Platform,
    failure: {
      accountId?: string;
      stage: Stage;
      kind: FailureKind;
      count?: number;
      retryAfterSeconds?: number;
      message?: string;
    },
  ): Promise<void> {
    await this.json(
      await this.caller.call("POST", `/v1/_test/publishing/script/${platform}/failures`, failure),
      201,
    );
  }

  async scriptStatus(
    platform: Platform,
    status: {
      accountId?: string;
      state: "published" | "processing" | "not_found" | "failed";
      externalPostId?: string;
      externalUrl?: string;
    },
  ): Promise<void> {
    const response = await this.caller.call(
      "PUT",
      `/v1/_test/publishing/script/${platform}/status`,
      status,
    );
    expect(response.status(), await response.text()).toBe(204);
  }

  async scriptLimits(
    platform: Platform,
    limits: {
      accountId?: string;
      remainingPosts?: number;
      privacyOptions?: string[];
      details?: Record<string, unknown>;
    },
  ): Promise<void> {
    const response = await this.caller.call(
      "PUT",
      `/v1/_test/publishing/script/${platform}/limits`,
      limits,
    );
    expect(response.status(), await response.text()).toBe(204);
  }

  async scriptIdentities(
    platform: Platform,
    identities: {
      externalId: string;
      handle?: string;
      displayName?: string;
      accountType?: string;
    }[],
  ): Promise<void> {
    const response = await this.caller.call(
      "PUT",
      `/v1/_test/publishing/script/${platform}/identities`,
      { identities },
    );
    expect(response.status(), await response.text()).toBe(204);
  }

  async calls(platform: Platform, accountId?: string): Promise<RecordedCall[]> {
    const query = new URLSearchParams({ platform });
    if (accountId !== undefined) query.set("accountId", accountId);
    const body = await this.json<{ calls: RecordedCall[] }>(
      await this.caller.call("GET", `/v1/_test/publishing/calls?${query.toString()}`),
      200,
    );
    return body.calls;
  }

  async accounts(includeDisconnected = false): Promise<AccountRecord[]> {
    const body = await this.json<{ items: AccountRecord[] }>(
      await this.caller.call(
        "GET",
        `/v1/publishing/accounts?limit=100&includeDisconnected=${String(includeDisconnected)}`,
      ),
      200,
    );
    return body.items;
  }

  async connectWithKey(
    platform: (typeof KEY_PLATFORMS)[number],
    secret: string,
  ): Promise<APIResponse> {
    return this.caller.call("POST", "/v1/publishing/accounts", {
      platform,
      credentials: keyCredentials(platform, secret),
    });
  }

  async startOAuth(platform: Platform, variant = "default"): Promise<APIResponse> {
    return this.caller.call("POST", `/v1/publishing/oauth/${platform}/start`, { variant });
  }

  async authorizationOf(
    platform: Platform,
    variant = "default",
  ): Promise<{ state: string; redirectUri: string; url: URL }> {
    const started = await this.json<{ authorizationUrl: string }>(
      await this.startOAuth(platform, variant),
      200,
    );
    const url = new URL(started.authorizationUrl);
    const state = url.searchParams.get("state");
    const redirectUri = url.searchParams.get("redirect_uri");
    if (state === null || redirectUri === null)
      throw new Error("The authorization URL is incomplete");
    return { state, redirectUri, url };
  }

  async callback(
    platform: Platform,
    query: { code?: string; state?: string; error?: string },
  ): Promise<APIResponse> {
    const parameters = new URLSearchParams(Object.entries(query));
    return this.caller.auth.send(
      "GET",
      `/v1/publishing/oauth/${platform}/callback?${parameters.toString()}`,
    );
  }

  async connectWithOAuth(platform: Platform, code: string): Promise<string> {
    const { state } = await this.authorizationOf(platform);
    const response = await this.callback(platform, { code, state });
    expect(response.status(), await response.text()).toBe(302);
    return response.headers()["location"] ?? "";
  }

  async createPublication(
    jobId: string,
    targets: TargetInput[],
    extra: { masterCaption?: string; scheduledAt?: string; timezone?: string } = {},
  ): Promise<APIResponse> {
    return this.caller.call("POST", "/v1/publications", { jobId, targets, ...extra });
  }

  async draft(
    jobId: string,
    targets: TargetInput[],
    extra: { masterCaption?: string; scheduledAt?: string; timezone?: string } = {},
  ): Promise<PublicationRecord> {
    return this.json<PublicationRecord>(await this.createPublication(jobId, targets, extra), 201);
  }

  async publishRequest(publicationId: string, key: string = randomUUID()): Promise<APIResponse> {
    return this.caller.call("POST", `/v1/publications/${publicationId}/publish`, undefined, {
      "Idempotency-Key": key,
    });
  }

  async publish(publicationId: string): Promise<PublicationRecord> {
    return this.json<PublicationRecord>(await this.publishRequest(publicationId), 202);
  }

  async get(publicationId: string): Promise<PublicationRecord> {
    return this.json<PublicationRecord>(
      await this.caller.call("GET", `/v1/publications/${publicationId}`),
      200,
    );
  }

  async cancel(publicationId: string): Promise<APIResponse> {
    return this.caller.call("POST", `/v1/publications/${publicationId}/cancel`);
  }

  async retry(publicationId: string, targetId: string): Promise<APIResponse> {
    return this.caller.call(
      "POST",
      `/v1/publications/${publicationId}/targets/${targetId}/retry`,
      undefined,
      { "Idempotency-Key": randomUUID() },
    );
  }

  async resolve(
    publicationId: string,
    targetId: string,
    body: { outcome: "published"; url: string } | { outcome: "retry" },
  ): Promise<APIResponse> {
    return this.caller.call(
      "POST",
      `/v1/publications/${publicationId}/targets/${targetId}/resolve`,
      body,
      { "Idempotency-Key": randomUUID() },
    );
  }

  async waitFor(
    publicationId: string,
    done: (publication: PublicationRecord) => boolean,
    timeout = PUBLISH_TIMEOUT_MS,
  ): Promise<PublicationRecord> {
    let latest: PublicationRecord | undefined;
    await expect
      .poll(
        async () => {
          latest = await this.get(publicationId);
          return done(latest);
        },
        { timeout, intervals: [250, 500, 1000, 2000] },
      )
      .toBe(true);
    if (latest === undefined) throw new Error("The publication was never read");
    return latest;
  }

  async waitForStatus(
    publicationId: string,
    statuses: readonly string[],
    timeout = PUBLISH_TIMEOUT_MS,
  ): Promise<PublicationRecord> {
    return this.waitFor(
      publicationId,
      (publication) => statuses.includes(publication.status),
      timeout,
    );
  }

  async waitForTarget(
    publicationId: string,
    targetId: string,
    statuses: readonly TargetStatus[],
    timeout = PUBLISH_TIMEOUT_MS,
  ): Promise<TargetRecord> {
    const publication = await this.waitFor(
      publicationId,
      (item) =>
        item.targets.some((target) => target.id === targetId && statuses.includes(target.status)),
      timeout,
    );
    const target = publication.targets.find((item) => item.id === targetId);
    if (target === undefined) throw new Error("The target disappeared");
    return target;
  }

  async openEvents(publicationId: string): Promise<EventStream> {
    await this.caller.call("GET", "/v1/auth/me");
    return EventStream.open(this.caller.auth, `/v1/publications/${publicationId}/events`);
  }
}

export interface PublishingUser {
  creator: Creator;
  api: PublishingApi;
}

export async function publishingUser(
  request: APIRequestContext,
  platforms: readonly Platform[] = ALL_PLATFORMS,
): Promise<PublishingUser> {
  const creator = await Creator.funded(request);
  const api = new PublishingApi(creator);
  await api.enable(platforms);
  return { creator, api };
}
