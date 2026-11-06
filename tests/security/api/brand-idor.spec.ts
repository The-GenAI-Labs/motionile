import { randomUUID } from "node:crypto";

import { type APIRequestContext, type APIResponse, expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import {
  ADMIN_BRAND_FONTS_PATH,
  BrandApi,
  brandName,
  type BrandProfile,
  brandProfileBody,
  stableProfile,
} from "../../support/brand.js";
import { Creator, prepareBuiltinVoice, SHORT_DURATION_SECONDS } from "../../support/generation.js";
import { MCP_SCOPES, McpClient } from "../../support/mcp.js";
import { createApiKey } from "../../support/mcp-oauth.js";
import { logoPng, part, PNG_TYPE } from "../../support/upload-samples.js";

interface BrandProfileList {
  profiles: { id: string; name: string }[];
}

const NOT_FOUND = "brand_profile_not_found";

let request: APIRequestContext;
let owner: Creator;
let stranger: Creator;
let ownerBrand: BrandApi;
let strangerBrand: BrandApi;
let profile: BrandProfile;
let strangerProfile: BrandProfile;

async function expectHidden(response: APIResponse): Promise<void> {
  await expectProblem(response, 404, NOT_FOUND);
  const body = await response.text();
  expect(body).not.toContain(profile.name);
  const logoPath = profile.logo === null ? null : new URL(profile.logo.url).pathname;
  if (logoPath !== null) expect(body).not.toContain(logoPath);
}

test.describe.configure({ mode: "serial", timeout: 120000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(300000);
  request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  owner = await Creator.funded(request);
  stranger = await Creator.funded(request);
  ownerBrand = new BrandApi(owner);
  strangerBrand = new BrandApi(stranger);
  const created = await ownerBrand.createProfile("Owner", {
    endCard: { enabled: true, ctaText: "Visit the owner", url: "https://owner.example.com" },
  });
  const withLogo = await ownerBrand.uploadLogo(created.id, part("logo.png", PNG_TYPE, logoPng()));
  expect(withLogo.status(), await withLogo.text()).toBe(200);
  profile = await ownerBrand.profile(created.id);
  strangerProfile = await strangerBrand.createProfile("Stranger");
});

test.afterAll(async () => {
  await request.dispose();
});

test("another user cannot read, change, default or delete a brand profile", async () => {
  await expectHidden(await strangerBrand.get(profile.id));
  await expectHidden(await strangerBrand.update(profile.id, { niche: "Taken over" }));
  await expectHidden(await strangerBrand.makeDefault(profile.id));
  await expectHidden(await strangerBrand.remove(profile.id));

  expect(stableProfile(await ownerBrand.profile(profile.id))).toEqual(stableProfile(profile));
});

test("another user cannot replace, remove or read colours from the logo of a brand profile", async () => {
  await expectHidden(
    await strangerBrand.uploadLogo(profile.id, part("logo.png", PNG_TYPE, logoPng())),
  );
  await expectHidden(await strangerBrand.deleteLogo(profile.id));
  await expectHidden(await strangerBrand.suggestPalette(profile.id));

  const unchanged = await ownerBrand.profile(profile.id);
  expect(unchanged.logo?.assetId).toBe(profile.logo?.assetId);
});

test("a missing profile and a profile of another user answer the same way", async () => {
  const missing = await strangerBrand.get(randomUUID());
  const foreign = await strangerBrand.get(profile.id);

  expect(missing.status()).toBe(foreign.status());
  const missingProblem = (await missing.json()) as Record<string, unknown>;
  const foreignProblem = (await foreign.json()) as Record<string, unknown>;
  expect(foreignProblem["code"]).toBe(missingProblem["code"]);
  expect(foreignProblem["title"]).toBe(missingProblem["title"]);
});

test("the profile list of another user never includes the profile", async () => {
  const listed = await strangerBrand.list();

  expect(listed.items.map((item) => item.id)).toEqual([strangerProfile.id]);
  expect(JSON.stringify(listed)).not.toContain(profile.id);
});

test("a video or an estimate cannot use the brand profile of another user", async () => {
  const before = await stranger.session.wallet();

  await expectHidden(
    await stranger.createJob({
      query: "How does DNS work?",
      options: {
        durationSeconds: SHORT_DURATION_SECONDS,
        reviewStoryboard: true,
        brandProfileId: profile.id,
      },
    }),
  );
  await expectHidden(
    await stranger.call("POST", "/v1/jobs/estimate", {
      options: { durationSeconds: SHORT_DURATION_SECONDS, brandProfileId: profile.id },
    }),
  );

  const wallet = await stranger.session.wallet();
  expect(wallet.reserved).toBe(0);
  expect(wallet.available).toBe(before.available);
});

test("opting out of the brand with a profile ID is refused instead of silently using it", async () => {
  const response = await stranger.call("POST", "/v1/jobs/estimate", {
    options: {
      durationSeconds: SHORT_DURATION_SECONDS,
      useBrand: false,
      brandProfileId: strangerProfile.id,
    },
  });

  expect(response.status(), await response.text()).toBe(422);
});

test("the estimate of a user without a profile ID applies only that user's default profile", async () => {
  const estimate = await stranger.session.json<{ brandProfileId: string | null }>(
    await stranger.call("POST", "/v1/jobs/estimate", {
      options: { durationSeconds: SHORT_DURATION_SECONDS },
    }),
    200,
  );

  expect(estimate.brandProfileId).toBe(strangerProfile.id);
});

test("a duplicate name or a second default is checked only against the user's own profiles", async () => {
  const sameName = await strangerBrand.create(brandProfileBody(profile.name, { isDefault: true }));
  expect(sameName.status(), await sameName.text()).toBe(201);
  const created = (await sameName.json()) as BrandProfile;

  expect(created.isDefault).toBe(true);
  expect((await ownerBrand.profile(profile.id)).isDefault).toBe(profile.isDefault);
  expect((await strangerBrand.remove(created.id)).status()).toBe(204);
});

test("MCP list_brand_profiles shows only the caller's profiles and never logo URLs or banned words", async () => {
  const banned = brandName("secret banned");
  const updated = await ownerBrand.update(profile.id, { bannedWords: [banned] });
  expect(updated.status(), await updated.text()).toBe(200);
  const strangerMcp = new McpClient(
    request,
    (await createApiKey(stranger.session, MCP_SCOPES)).key,
  );
  const ownerMcp = new McpClient(request, (await createApiKey(owner.session, MCP_SCOPES)).key);

  const strangerList = await strangerMcp.call<BrandProfileList>("list_brand_profiles");
  const ownerList = await ownerMcp.call<BrandProfileList>("list_brand_profiles");

  expect(strangerList.profiles.map((item) => item.id)).not.toContain(profile.id);
  expect(ownerList.profiles.map((item) => item.id)).toContain(profile.id);
  const ownerText = JSON.stringify(ownerList);
  expect(ownerText).not.toContain(banned);
  if (profile.logo !== null) expect(ownerText).not.toContain(new URL(profile.logo.url).pathname);
});

test("the admin font library refuses a user without the font permission", async () => {
  await expectProblem(await stranger.call("GET", ADMIN_BRAND_FONTS_PATH), 403, "permission_denied");
  const change = await stranger.call("PATCH", `${ADMIN_BRAND_FONTS_PATH}/poppins`, {
    isEnabled: false,
  });

  expect(change.status()).toBe(403);
  const fonts = await strangerBrand.fonts();
  expect(fonts.map((font) => font.key)).toContain("poppins");
});
