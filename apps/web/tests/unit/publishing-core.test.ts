import { zPlatform } from "@motionile/api-contract";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  chooseSelection,
  connectWithKey,
  disconnectAccount,
  getSelection,
  listAccounts,
  startOAuth,
  validateAccount,
} from "@/features/publishing/api/publishing.api";
import {
  callbackFailureMessage,
  publishingErrorMessage,
  publishingGuidance,
} from "@/features/publishing/errors";
import {
  DEFAULT_VARIANT,
  PAGES_VARIANT,
  platformFlagKey,
  platformInfo,
  platformList,
  platformName,
  platformsOfKind,
  variantForAccount,
} from "@/features/publishing/platforms";
import { publishingKeys } from "@/features/publishing/query-keys";
import {
  deletionCodeSchema,
  emptyKeyFormValues,
  isAllowedAuthorizationUrl,
  isHttpsUrl,
  keyCredentials,
  keyFormSchema,
  parseCallback,
} from "@/features/publishing/schemas/publishing.schema";
import { ApiError } from "@/lib/api/api-error";

import { account, SELECTION_ID, selectionView, YOUTUBE_ACCOUNT_ID } from "./publishing-fixtures";

const client = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  delete: vi.fn(),
}));

vi.mock("@/lib/api/client", () => ({ apiClient: client }));

beforeEach(() => {
  vi.clearAllMocks();
});

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

describe("platform metadata", () => {
  it("describes every platform the API knows exactly once", () => {
    expect(platformList.map((platform) => platform.id).toSorted()).toEqual(
      [...zPlatform.options].toSorted(),
    );
    for (const platform of platformList) {
      expect(platformInfo[platform.id]).toBe(platform);
      expect(platformName(platform.id)).toBe(platform.name);
    }
  });

  it("groups the platforms by kind", () => {
    expect(platformsOfKind("video").map((platform) => platform.id)).toEqual([
      "youtube",
      "tiktok",
      "instagram",
    ]);
    expect(platformsOfKind("social").map((platform) => platform.id)).toEqual([
      "facebook",
      "linkedin",
      "threads",
      "x",
    ]);
    expect(platformsOfKind("blog").map((platform) => platform.id)).toEqual([
      "blogger",
      "devto",
      "hashnode",
      "wordpress",
      "ghost",
    ]);
  });

  it("connects the four blog services with a key and every other platform with OAuth", () => {
    const keyPlatforms = platformList.filter((platform) => platform.method === "key");

    expect(keyPlatforms.map((platform) => platform.id)).toEqual([
      "devto",
      "hashnode",
      "wordpress",
      "ghost",
    ]);
    for (const platform of platformList) {
      expect(platform.keyForm !== null).toBe(platform.method === "key");
    }
  });

  it("explains where to find each key and asks for the site address of self-hosted blogs", () => {
    for (const platform of platformList) {
      if (platform.keyForm === null) {
        continue;
      }
      expect(platform.keyForm.steps.length).toBeGreaterThanOrEqual(3);
      expect(platform.keyForm.helpUrl).toMatch(/^https:\/\//);
      expect(platform.keyForm.fields.some((field) => field.kind === "secret")).toBe(true);
    }
    for (const id of ["wordpress", "ghost"] as const) {
      expect(platformInfo[id].keyForm.fields.map((field) => field.name)).toContain("site_url");
    }
    expect(platformInfo.wordpress.keyForm.fields.map((field) => field.name)).toEqual([
      "site_url",
      "username",
      "application_password",
    ]);
  });

  it("offers LinkedIn profile and Company Pages and a single connect everywhere else", () => {
    expect(platformInfo.linkedin.variants.map((variant) => variant.id)).toEqual([
      DEFAULT_VARIANT,
      PAGES_VARIANT,
    ]);
    for (const platform of platformList.filter((item) => item.id !== "linkedin")) {
      expect(platform.variants).toHaveLength(1);
    }
  });

  it("reconnects LinkedIn organisations through the Pages variant only", () => {
    expect(variantForAccount("linkedin", "organization")).toBe(PAGES_VARIANT);
    expect(variantForAccount("linkedin", "member")).toBe(DEFAULT_VARIANT);
    expect(variantForAccount("linkedin", null)).toBe(DEFAULT_VARIANT);
    expect(variantForAccount("youtube", "organization")).toBe(DEFAULT_VARIANT);
  });

  it("builds the per platform flag key", () => {
    expect(platformFlagKey("tiktok")).toBe("publishing.tiktok");
  });
});

describe("callback parsing", () => {
  it("reads a connected result", () => {
    expect(parseCallback({ result: "connected", platform: "youtube" })).toEqual({
      result: "connected",
      platform: "youtube",
      selection: null,
      code: null,
    });
  });

  it("reads a selection result only with a selection id and a platform", () => {
    expect(
      parseCallback({ result: "selection", platform: "facebook", selection: SELECTION_ID }),
    ).toMatchObject({ result: "selection", selection: SELECTION_ID });
    expect(parseCallback({ result: "selection", platform: "facebook" })).toBeNull();
    expect(parseCallback({ result: "selection", selection: SELECTION_ID })).toBeNull();
  });

  it("reads a failure code and takes the first value of repeated parameters", () => {
    expect(
      parseCallback({
        result: ["failed", "connected"],
        platform: ["x"],
        code: "oauth_state_invalid",
      }),
    ).toEqual({ result: "failed", platform: "x", selection: null, code: "oauth_state_invalid" });
  });

  it("ignores values that are not part of the contract", () => {
    expect(parseCallback({})).toBeNull();
    expect(parseCallback({ result: "pwned" })).toBeNull();
    expect(parseCallback({ result: "failed", platform: "myspace" })).toBeNull();
    expect(parseCallback({ result: "failed", code: "<script>alert(1)</script>" })).toBeNull();
    expect(
      parseCallback({ result: "selection", platform: "facebook", selection: "../etc" }),
    ).toBeNull();
  });
});

describe("authorization address checks", () => {
  it("accepts https addresses without credentials", () => {
    expect(isAllowedAuthorizationUrl("https://accounts.google.com/o/oauth2/v2/auth", false)).toBe(
      true,
    );
  });

  it("refuses scripts, relative values, credentials and plain http", () => {
    expect(isAllowedAuthorizationUrl("javascript:alert(1)", true)).toBe(false);
    expect(isAllowedAuthorizationUrl("/relative", true)).toBe(false);
    expect(isAllowedAuthorizationUrl("https://user:pass@example.com/", true)).toBe(false);
    expect(isAllowedAuthorizationUrl("http://example.com/auth", false)).toBe(false);
    expect(isAllowedAuthorizationUrl("http://example.com/auth", true)).toBe(false);
  });

  it("accepts plain http only on a local host and only when fake providers are allowed", () => {
    expect(isAllowedAuthorizationUrl("http://localhost:9000/authorize", true)).toBe(true);
    expect(isAllowedAuthorizationUrl("http://127.0.0.1:9000/authorize", true)).toBe(true);
    expect(isAllowedAuthorizationUrl("http://localhost:9000/authorize", false)).toBe(false);
  });

  it("recognises https site addresses", () => {
    expect(isHttpsUrl("https://blog.example.com/news")).toBe(true);
    expect(isHttpsUrl("http://blog.example.com")).toBe(false);
    expect(isHttpsUrl("https://u:p@blog.example.com")).toBe(false);
    expect(isHttpsUrl("not a url")).toBe(false);
  });

  it("accepts deletion confirmation codes of a sane shape only", () => {
    expect(deletionCodeSchema.safeParse("abc123_DEF-456").success).toBe(true);
    expect(deletionCodeSchema.safeParse("abc").success).toBe(false);
    expect(deletionCodeSchema.safeParse("<img src=x onerror=alert(1)>").success).toBe(false);
  });
});

describe("key form validation", () => {
  it("requires the key and the site address for Ghost and checks their shape", () => {
    const schema = keyFormSchema(platformInfo.ghost);

    expect(schema.safeParse({ site_url: "", admin_api_key: "" }).success).toBe(false);
    expect(
      schema.safeParse({ site_url: "http://blog.example.com", admin_api_key: "a:b" }).success,
    ).toBe(false);
    expect(
      schema.safeParse({ site_url: "https://blog.example.com", admin_api_key: "nocolon" }).success,
    ).toBe(false);
    expect(
      schema.safeParse({ site_url: " https://blog.example.com ", admin_api_key: " 64f0:abcd " })
        .data,
    ).toEqual({ site_url: "https://blog.example.com", admin_api_key: "64f0:abcd" });
  });

  it("lets the Hashnode publication be empty and drops empty values from the request", () => {
    const schema = keyFormSchema(platformInfo.hashnode);
    const parsed = schema.parse({ api_key: "token-123", publication_id: "" });

    expect(parsed).toEqual({ api_key: "token-123", publication_id: "" });
    expect(keyCredentials(parsed as Record<string, string>)).toEqual({ api_key: "token-123" });
  });

  it("rejects values longer than the server accepts", () => {
    const schema = keyFormSchema(platformInfo.devto);

    expect(schema.safeParse({ api_key: "k".repeat(257) }).success).toBe(false);
    expect(schema.safeParse({ api_key: "k".repeat(256) }).success).toBe(true);
  });

  it("starts every form empty", () => {
    expect(emptyKeyFormValues(platformInfo.wordpress)).toEqual({
      site_url: "",
      username: "",
      application_password: "",
    });
    expect(emptyKeyFormValues(platformInfo.youtube)).toEqual({});
  });
});

describe("guidance", () => {
  it("explains the problem codes the API and the OAuth callback use", () => {
    for (const code of [
      "platform_not_enabled",
      "platform_not_configured",
      "platform_unavailable",
      "credential_fields_invalid",
      "connection_rejected",
      "account_limit_reached",
      "oauth_state_invalid",
      "selection_not_found",
      "selection_invalid",
      "instagram_professional_required",
      "authorization_url_invalid",
    ]) {
      expect(publishingGuidance[code]).toBeTruthy();
    }
  });

  it("maps API errors and falls back for unknown codes", () => {
    expect(publishingErrorMessage(problem("account_limit_reached", 409))).toContain("limit");
    expect(publishingErrorMessage(problem("something_new", 500))).toMatch(/Something went wrong/);
  });

  it("tells the user how long to wait when rate limited", () => {
    const limited = new ApiError({
      kind: "http",
      status: 429,
      code: "rate_limited",
      title: "Too many",
      detail: null,
      retryAfterSeconds: 42,
    });

    expect(publishingErrorMessage(limited)).toContain("42 seconds");
  });

  it("uses a generic sentence for an unknown callback code", () => {
    expect(callbackFailureMessage(null)).toMatch(/could not be completed/);
    expect(callbackFailureMessage("nonsense")).toMatch(/could not be completed/);
    expect(callbackFailureMessage("instagram_professional_required")).toMatch(/professional/);
  });
});

describe("query keys", () => {
  it("nests every key under the feature root", () => {
    expect(publishingKeys.accountList({ includeDisconnected: false })).toEqual([
      "publishing",
      "accounts",
      { includeDisconnected: false },
    ]);
    expect(publishingKeys.selection("abc")).toEqual(["publishing", "selection", "abc"]);
  });
});

describe("publishing api", () => {
  it("lists accounts with the page size and validates the page", async () => {
    client.get.mockResolvedValue({ data: { items: [account()], nextCursor: null } });

    await expect(listAccounts({ includeDisconnected: false }, "cursor-1")).resolves.toEqual({
      items: [account()],
      nextCursor: null,
    });

    expect(client.get).toHaveBeenCalledExactlyOnceWith("/v1/publishing/accounts", {
      authenticated: true,
      params: { includeDisconnected: false, cursor: "cursor-1", limit: 100 },
    });
  });

  it("rejects a page that breaks the contract", async () => {
    client.get.mockResolvedValue({ data: { items: [{ ...account(), status: "weird" }] } });

    await expect(listAccounts({ includeDisconnected: false })).rejects.toThrow();
  });

  it("connects with a key by sending the platform and the credential fields", async () => {
    client.post.mockResolvedValue({ data: account({ platform: "devto" }) });

    await connectWithKey({ platform: "devto", credentials: { api_key: "secret-key" } });

    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      "/v1/publishing/accounts",
      { platform: "devto", credentials: { api_key: "secret-key" } },
      { authenticated: true },
    );
  });

  it("validates and disconnects an account by id", async () => {
    client.post.mockResolvedValue({ data: account() });
    client.delete.mockResolvedValue({ data: undefined });

    await validateAccount(YOUTUBE_ACCOUNT_ID);
    await disconnectAccount(YOUTUBE_ACCOUNT_ID);

    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      `/v1/publishing/accounts/${YOUTUBE_ACCOUNT_ID}/validate`,
      undefined,
      { authenticated: true },
    );
    expect(client.delete).toHaveBeenCalledExactlyOnceWith(
      `/v1/publishing/accounts/${YOUTUBE_ACCOUNT_ID}`,
      { authenticated: true },
    );
  });

  it("refuses an account id that is not a UUID before sending anything", async () => {
    await expect(disconnectAccount("../../admin")).rejects.toThrow();
    await expect(validateAccount("1")).rejects.toThrow();

    expect(client.delete).not.toHaveBeenCalled();
    expect(client.post).not.toHaveBeenCalled();
  });

  it("starts OAuth with the variant and returns the authorization address", async () => {
    client.post.mockResolvedValue({
      data: { authorizationUrl: "https://accounts.google.com/o/oauth2/v2/auth?state=abc" },
    });

    await expect(startOAuth({ platform: "youtube", variant: "default" })).resolves.toBe(
      "https://accounts.google.com/o/oauth2/v2/auth?state=abc",
    );

    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      "/v1/publishing/oauth/youtube/start",
      { variant: "default" },
      { authenticated: true },
    );
  });

  it("refuses an unsafe authorization address from the server", async () => {
    client.post.mockResolvedValue({ data: { authorizationUrl: "javascript:alert(1)" } });

    await expect(startOAuth({ platform: "youtube", variant: "default" })).rejects.toMatchObject({
      code: "authorization_url_invalid",
    });
  });

  it("refuses an unknown platform before sending anything", async () => {
    await expect(
      startOAuth({ platform: "myspace" as never, variant: "default" }),
    ).rejects.toThrow();

    expect(client.post).not.toHaveBeenCalled();
  });

  it("reads and answers a selection", async () => {
    client.get.mockResolvedValue({ data: selectionView() });
    client.post.mockResolvedValue({ data: { accounts: [account()] } });

    await expect(getSelection(SELECTION_ID)).resolves.toEqual(selectionView());
    await chooseSelection({ selectionId: SELECTION_ID, externalAccountIds: ["page-1"] });

    expect(client.get).toHaveBeenCalledExactlyOnceWith(
      `/v1/publishing/selections/${SELECTION_ID}`,
      { authenticated: true },
    );
    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      `/v1/publishing/selections/${SELECTION_ID}`,
      { externalAccountIds: ["page-1"] },
      { authenticated: true },
    );
  });

  it("refuses an empty choice and a malformed selection id", async () => {
    await expect(
      chooseSelection({ selectionId: SELECTION_ID, externalAccountIds: [] }),
    ).rejects.toThrow();
    await expect(getSelection("../x")).rejects.toThrow();

    expect(client.get).not.toHaveBeenCalled();
    expect(client.post).not.toHaveBeenCalled();
  });
});
