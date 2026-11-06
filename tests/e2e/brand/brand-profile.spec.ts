import { expect, test } from "@playwright/test";

import {
  BODY_FAMILY,
  BRAND_PALETTE,
  BrandApi,
  brandName,
  HEADING_FAMILY,
  HEADING_FONT,
  LOW_CONTRAST_PALETTE,
} from "../../support/brand.js";
import {
  brandForm,
  createProfileInEditor,
  saveProfile,
  switchOn,
  uploadLogoInEditor,
} from "../../support/brand-ui.js";
import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { chooseBrandProfile, createForm } from "../../support/formats-ui.js";
import { COMPLETION_TIMEOUT_MS } from "../../support/generation.js";
import {
  chooseLandscapeOnly,
  DNS_QUERY,
  E2E_DURATION_SECONDS,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  setLengthSeconds,
  setStoryboardReview,
  submitCreateForm,
  type Workspace,
} from "../../support/generation-ui.js";
import { MediaClient } from "../../support/media.js";
import { trustJob } from "../../support/trust.js";
import { logoPng } from "../../support/upload-samples.js";

interface BrandedRenderOptions {
  runtimeVersion?: string;
  brand?: {
    tokens: {
      palette: Record<string, string>;
      headingFamily: string;
      bodyFamily: string;
      intro: { enabled: boolean };
      endCard: { enabled: boolean; ctaText?: string | null };
      logo: { assetId: string } | null;
    };
  };
}

const CALL_TO_ACTION = "Follow for weekly explainers";

let workspace: Workspace;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
});

test.afterAll(async () => {
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a creator builds a brand profile in the editor and the next video is rendered with it", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 300000);
  const { creator } = workspace;
  const name = brandName("E2E brand");
  await signInAs(page, creator.session);

  await page.goto("/brand");
  await expect(page.getByRole("heading", { name: "No brand profiles yet" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Create a brand profile" })).toHaveAttribute(
    "href",
    "/brand/new",
  );

  const profileId = await createProfileInEditor(page, name, BRAND_PALETTE, {
    heading: HEADING_FAMILY,
    body: BODY_FAMILY,
  });
  const form = brandForm(page, `Edit ${name}`);
  await expect(form.getByLabel("Profile name", { exact: true })).toHaveValue(name);

  const contrast = form.getByRole("list", { name: "Contrast checks" });
  await form.getByLabel("Muted text colour", { exact: true }).fill(LOW_CONTRAST_PALETTE.mutedText);
  await expect(contrast.getByRole("listitem").filter({ hasText: "too low" }).first()).toBeVisible();
  await form.getByLabel("Muted text colour", { exact: true }).fill(BRAND_PALETTE.mutedText);
  await expect(contrast.getByRole("listitem").filter({ hasText: "too low" })).toHaveCount(0);

  await uploadLogoInEditor(form, logoPng());
  await form.getByRole("button", { name: "Generate from logo", exact: true }).click();
  await expect(form.getByRole("list", { name: "Suggested colours" })).toBeVisible({
    timeout: 60000,
  });
  await switchOn(form, "Open videos with a logo reveal");
  await switchOn(form, "Close videos with an end card");
  await form.getByLabel("Call to action", { exact: true }).fill(CALL_TO_ACTION);
  await saveProfile(form);

  const saved = await new BrandApi(creator).profile(profileId);
  expect(saved.isDefault).toBe(true);
  expect(saved.palette).toEqual(BRAND_PALETTE);
  expect(saved.headingFont).toBe(HEADING_FONT);
  expect(saved.logo?.format).toBe("png");
  expect(saved.intro.enabled).toBe(true);
  expect(saved.endCard).toEqual(
    expect.objectContaining({ enabled: true, ctaText: CALL_TO_ACTION }),
  );

  await page.goto("/brand");
  const card = page
    .getByRole("list", { name: "Brand profiles" })
    .getByRole("listitem")
    .filter({ has: page.getByRole("heading", { name: new RegExp(`^${name}`) }) });
  await expect(card.getByText("Default", { exact: true })).toBeVisible();

  await page.goto("/create");
  const create = createForm(page);
  await create.getByRole("textbox", { name: "What should the video explain?" }).fill(DNS_QUERY);
  await chooseBrandProfile(create, name);
  await setLengthSeconds(page, E2E_DURATION_SECONDS);
  await chooseLandscapeOnly(page);
  await setStoryboardReview(page, false);
  const jobId = await submitCreateForm(page);

  const finished = await creator.waitForJob(jobId, ["completed"], COMPLETION_TIMEOUT_MS);
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });
  expect((await trustJob(creator, jobId)).brandProfileId).toBe(profileId);
  expect(finished.renderId).not.toBeNull();
  const render = await creator.session.json<{ options: BrandedRenderOptions }>(
    await new MediaClient(creator.session).render(finished.renderId ?? ""),
    200,
  );
  const tokens = render.options.brand?.tokens;
  expect(render.options.runtimeVersion).toBe("1.1");
  expect(tokens?.palette).toEqual(BRAND_PALETTE);
  expect(tokens?.headingFamily).toBe(HEADING_FAMILY);
  expect(tokens?.bodyFamily).toBe(BODY_FAMILY);
  expect(tokens?.intro.enabled).toBe(true);
  expect(tokens?.endCard).toEqual(
    expect.objectContaining({ enabled: true, ctaText: CALL_TO_ACTION }),
  );
  expect(tokens?.logo?.assetId).toBe(saved.logo?.assetId);
});

test("choosing no brand on the create page makes a video without the profile", async ({ page }) => {
  test.setTimeout(240000);
  const { creator } = workspace;
  await signInAs(page, creator.session);

  await page.goto("/create");
  const create = createForm(page);
  await create.getByRole("textbox", { name: "What should the video explain?" }).fill(DNS_QUERY);
  await chooseBrandProfile(create, "No brand");
  await setLengthSeconds(page, E2E_DURATION_SECONDS);
  await chooseLandscapeOnly(page);
  await setStoryboardReview(page, true);
  const jobId = await submitCreateForm(page);

  expect((await trustJob(creator, jobId)).brandProfileId).toBeNull();
  expect((await creator.cancel(jobId)).status()).toBe(202);
});
