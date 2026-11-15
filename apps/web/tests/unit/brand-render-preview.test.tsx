import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BrandRenderPreviewPanel } from "@/features/brand/components/brand-render-preview";
import {
  PREVIEW_MIN_REFRESH_MS,
  PREVIEW_POLL_MS,
  previewRefetchInterval,
} from "@/features/brand/hooks/use-brand-render-preview";
import type { BrandRenderPreview } from "@/features/brand/types/brand.types";
import { ApiError } from "@/lib/api/api-error";

import { PROFILE_ID } from "./brand-fixtures";
import { renderWithQuery } from "./render-with-query";

const brandApi = vi.hoisted(() => ({
  getBrandPreview: vi.fn(),
  requestBrandPreview: vi.fn(),
}));

vi.mock("@/features/brand/api/brand.api", () => brandApi);

const ASPECTS = ["16:9", "9:16", "1:1"] as const;
const SIZES = { "16:9": [1920, 1080], "9:16": [1080, 1920], "1:1": [1080, 1080] } as const;

const preview = (overrides: Partial<BrandRenderPreview> = {}): BrandRenderPreview => ({
  previewId: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de0f1",
  profileId: PROFILE_ID,
  status: "pending",
  scenes: ["intro", "endCard"],
  aspects: [...ASPECTS],
  stills: [],
  errorCode: null,
  outdated: false,
  requestedAt: "2026-11-15T10:00:00Z",
  finishedAt: null,
  expiresAt: null,
  ...overrides,
});

const readyPreview = (overrides: Partial<BrandRenderPreview> = {}): BrandRenderPreview =>
  preview({
    status: "ready",
    finishedAt: "2026-11-15T10:00:20Z",
    expiresAt: "2026-11-15T10:15:00Z",
    stills: (["intro", "endCard"] as const).flatMap((scene) =>
      ASPECTS.map((aspect) => ({
        scene,
        aspect,
        url: `https://media.motionile.test/work/brand-previews/${scene}-${aspect.replace(":", "x")}.png`,
        width: SIZES[aspect][0],
        height: SIZES[aspect][1],
      })),
    ),
    ...overrides,
  });

beforeEach(() => {
  vi.clearAllMocks();
  brandApi.getBrandPreview.mockResolvedValue(null);
  brandApi.requestBrandPreview.mockResolvedValue(preview());
});

describe("BrandRenderPreviewPanel", () => {
  it("requests a free preview and reports that the stills are rendering", async () => {
    const user = userEvent.setup();
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    const region = await screen.findByRole("region", { name: "Rendered stills" });
    await user.click(within(region).getByRole("button", { name: "Render preview" }));

    await waitFor(() => {
      expect(brandApi.requestBrandPreview).toHaveBeenCalledWith(PROFILE_ID);
    });
    expect(await within(region).findByRole("status")).toHaveTextContent("Rendering the stills");
    expect(within(region).getByRole("button", { name: "Render again" })).toBeDisabled();
  });

  it("shows every still per scene and aspect with an accessible name", async () => {
    brandApi.getBrandPreview.mockResolvedValue(readyPreview());
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    const intro = await screen.findByRole("list", { name: "Logo intro stills" });
    const endCard = screen.getByRole("list", { name: "End card stills" });
    expect(within(intro).getAllByRole("img")).toHaveLength(3);
    expect(within(endCard).getAllByRole("img")).toHaveLength(3);
    for (const aspect of ASPECTS) {
      expect(within(intro).getByRole("img", { name: `Logo intro at ${aspect}` })).toBeVisible();
      expect(within(endCard).getByRole("img", { name: `End card at ${aspect}` })).toBeVisible();
    }
    expect(screen.getByRole("button", { name: "Render again" })).toBeEnabled();
  });

  it("only shows the scenes the profile has turned on", async () => {
    brandApi.getBrandPreview.mockResolvedValue(readyPreview({ scenes: ["endCard"] }));
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    expect(await screen.findByRole("list", { name: "End card stills" })).toBeVisible();
    expect(screen.queryByRole("list", { name: "Logo intro stills" })).not.toBeInTheDocument();
  });

  it("says when the stills show an earlier version of the profile", async () => {
    brandApi.getBrandPreview.mockResolvedValue(readyPreview({ outdated: true }));
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    expect(await screen.findByRole("status")).toHaveTextContent(
      "an earlier version of the profile",
    );
  });

  it("explains a failed render and offers to render again", async () => {
    brandApi.getBrandPreview.mockResolvedValue(
      preview({ status: "failed", errorCode: "timeout", finishedAt: "2026-11-15T10:01:00Z" }),
    );
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("took too long to render");
    expect(screen.getByRole("button", { name: "Render again" })).toBeEnabled();
  });

  it("maps a refused request to guidance", async () => {
    const user = userEvent.setup();
    brandApi.requestBrandPreview.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 409,
        code: "brand_preview_unavailable",
        title: "Unavailable",
        detail: null,
      }),
    );
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    await user.click(await screen.findByRole("button", { name: "Render preview" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Turn on the logo intro or the end card",
    );
  });

  it("asks to wait while another preview of the account is rendering", async () => {
    const user = userEvent.setup();
    brandApi.requestBrandPreview.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 409,
        code: "brand_preview_pending",
        title: "Pending",
        detail: null,
      }),
    );
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    await user.click(await screen.findByRole("button", { name: "Render preview" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Another brand preview is still rendering",
    );
  });

  it.each([
    ["validation_failed", "did not pass the render checks"],
    ["brand_preview_expired", "waited too long"],
  ])("explains the %s failure", async (errorCode, message) => {
    brandApi.getBrandPreview.mockResolvedValue(
      preview({ status: "failed", errorCode, finishedAt: "2026-11-15T10:01:00Z" }),
    );
    renderWithQuery(<BrandRenderPreviewPanel profileId={PROFILE_ID} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });
});

describe("previewRefetchInterval", () => {
  const now = Date.parse("2026-11-15T10:00:00Z");

  it("polls while pending and stops when there is nothing to follow", () => {
    expect(previewRefetchInterval(preview(), now)).toBe(PREVIEW_POLL_MS);
    expect(previewRefetchInterval(null, now)).toBe(false);
    expect(previewRefetchInterval(preview({ status: "failed" }), now)).toBe(false);
  });

  it("refreshes the signed links before they expire", () => {
    expect(previewRefetchInterval(readyPreview(), now)).toBe(15 * 60_000 - 30_000);
    expect(previewRefetchInterval(readyPreview({ expiresAt: "2026-11-15T10:00:10Z" }), now)).toBe(
      PREVIEW_MIN_REFRESH_MS,
    );
  });
});
