import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ClaimsList } from "@/features/generation/components/claims-list";
import { isStockPreviewHost } from "@/features/generation/components/stock-picker";
import { StoryboardEditor } from "@/features/generation/components/storyboard-editor";
import { orientationOf, stockKindOf } from "@/features/generation/schemas/scene-media.schema";
import {
  keepClaims,
  mergeMediaRequests,
  toDraft,
  toStoryboard,
} from "@/features/generation/schemas/storyboard.schema";
import type {
  AnyStoryboard,
  MediaRequest,
  StoryboardView,
} from "@/features/generation/types/generation.types";
import { ApiError } from "@/lib/api/api-error";

import { formatList } from "./format-fixtures";
import { JOB_ID, jobDetail, scene, storyboardView } from "./generation-fixtures";
import { renderWithQuery } from "./render-with-query";
import { nth } from "./test-helpers";

const api = vi.hoisted(() => ({
  updateStoryboard: vi.fn(),
  approveJob: vi.fn(),
  regenerateStoryboard: vi.fn(),
  getStoryboard: vi.fn(),
  getJob: vi.fn(),
}));
const mediaApi = vi.hoisted(() => ({
  listJobMedia: vi.fn(),
  searchStock: vi.fn(),
  resolveStock: vi.fn(),
  uploadSceneImage: vi.fn(),
}));
const formatsApi = vi.hoisted(() => ({ listFormats: vi.fn() }));
const platformApi = vi.hoisted(() => ({ publicSettings: vi.fn(), evaluatedFlags: vi.fn() }));

vi.mock("@/features/generation/api/generation.api", () => api);
vi.mock("@/features/generation/api/scene-media.api", () => mediaApi);
vi.mock("@/features/generation/api/formats.api", () => formatsApi);
vi.mock("@/features/platform/api/platform.api", () => platformApi);

const ASSET_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df001";
const MEDIA_ROW_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df002";
const CHUNK_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df003";

const heroRequest: MediaRequest = {
  id: "hero",
  role: "photo",
  description: "A tidy desk with a laptop",
  altText: "Desk with a laptop",
  aspects: ["16:9"],
  mood: null,
};

const v3View = (overrides: Partial<StoryboardView> = {}): StoryboardView =>
  storyboardView({
    content: {
      version: 3,
      videoType: "promo-ad",
      brandProfileId: null,
      title: "Flowboard",
      summary: "Meet Flowboard.",
      audienceLevel: "beginner",
      language: "en",
      targetDurationMs: 12_000,
      aspects: ["16:9"],
      styleSkill: "minimal-dark",
      scenes: [{ ...scene(0), mediaRequests: [heroRequest] }, scene(1), scene(2)],
      claims: [
        { id: "teams", text: "Used by 2,000 teams", source: "user_input", sceneIds: ["s1"] },
        {
          id: "speed",
          text: "Plans load in under a second",
          source: "knowledge_chunk",
          sourceRef: CHUNK_ID,
          sceneIds: ["s2", "s3"],
        },
        {
          id: "press",
          text: "Featured in the news",
          source: "web_source",
          sourceRef: "https://news.example/story",
          sceneIds: ["s3"],
        },
      ],
    },
    ...overrides,
  });

const stockItem = {
  provider: "pexels" as const,
  stockId: "12345",
  kind: "photo" as const,
  previewUrl: "https://images.pexels.com/photos/12345/preview.jpeg",
  pageUrl: "https://www.pexels.com/photo/12345/",
  authorName: "Jane Lens",
  authorUrl: "https://www.pexels.com/@jane",
  attribution: "Photo by Jane Lens on Pexels",
  licenseName: "Pexels License",
  licenseUrl: "https://www.pexels.com/license/",
  width: 1920,
  height: 1080,
  durationMs: null,
};

const attributionLinks = [
  {
    provider: "pixabay" as const,
    text: "Images and videos from Pixabay",
    url: "https://pixabay.com/",
  },
  { provider: "pexels" as const, text: "Photos provided by Pexels", url: "https://www.pexels.com" },
];

const settings = (overrides: Record<string, unknown> = {}) => ({
  settings: {
    "media.enabled": true,
    "media.generation_enabled": true,
    "media.stock_enabled": true,
    "media.uploads_enabled": true,
    "charging.generated_image_credits": 5,
    ...overrides,
  },
});

const editor = (view: StoryboardView = v3View()) => {
  renderWithQuery(<StoryboardEditor jobId={JOB_ID} view={view} onReload={vi.fn()} />);
};

const savedContent = (): AnyStoryboard => {
  const call = nth(api.updateStoryboard.mock.calls, 0) as [string, { content: AnyStoryboard }];
  return call[1].content;
};

const heroSelection = () => {
  const content = savedContent();
  return content.version === 3 ? content.scenes[0]?.mediaRequests?.[0]?.selection : undefined;
};

const panel = () => screen.getByRole("listitem", { name: "Photo 1 for scene 1" });

beforeEach(() => {
  vi.clearAllMocks();
  api.updateStoryboard.mockImplementation((_, input: { content: AnyStoryboard }) =>
    Promise.resolve(v3View({ version: 2, content: input.content })),
  );
  api.getJob.mockResolvedValue(
    jobDetail({
      status: "awaiting_approval",
      citations: [
        {
          sceneId: "s2",
          citations: [
            {
              chunkId: CHUNK_ID,
              excerpt: "Loads fast",
              heading: null,
              sourceTitle: "Flowboard benchmarks",
              sourceUri: null,
            },
          ],
        },
      ],
    }),
  );
  formatsApi.listFormats.mockResolvedValue(formatList);
  platformApi.publicSettings.mockResolvedValue(settings());
  platformApi.evaluatedFlags.mockResolvedValue({ flags: {} });
  mediaApi.listJobMedia.mockResolvedValue({
    items: [
      {
        id: MEDIA_ROW_ID,
        sceneId: "s1",
        requestId: "hero",
        role: "photo",
        status: "ready",
        source: "stock",
        position: 0,
        aiGenerated: false,
        assetId: ASSET_ID,
        kind: "image",
        failureCode: null,
        previewUrl: "https://cdn.motionile.test/media/hero.webp",
        credit: { source: "stock", attribution: "Photo by Ravi on Pixabay", provider: "pixabay" },
      },
    ],
    credits: ["Photo by Ravi on Pixabay"],
    attributionLinks,
  });
  mediaApi.searchStock.mockResolvedValue({ items: [stockItem], attributionLinks });
  mediaApi.resolveStock.mockResolvedValue({ item: stockItem, attributionLinks });
  mediaApi.uploadSceneImage.mockResolvedValue({
    assetId: ASSET_ID,
    kind: "image",
    width: 1600,
    height: 900,
    variants: {},
    previewUrl: "https://media.motionile.test/upload.webp",
  });
});

describe("scene media panel", () => {
  it("shows the request, the chosen media and its credit", async () => {
    editor();
    const card = panel();
    expect(within(card).getByText("A tidy desk with a laptop")).toBeInTheDocument();
    expect(within(card).getByText("Alt text: Desk with a laptop")).toBeInTheDocument();
    expect(await within(card).findByText("Photo by Ravi on Pixabay")).toBeInTheDocument();
    expect(within(card).getByRole("img", { name: "Desk with a laptop" })).toBeInTheDocument();
    expect(within(card).getByText("Motionile keeps the image shown here.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Images for scene 2" })).not.toBeInTheDocument();
  });

  it("asks for a new generated image with its cost and saves the selection", async () => {
    const user = userEvent.setup();
    editor();
    await user.click(
      await within(panel()).findByRole("button", {
        name: "Generate a new image for scene 1, photo 1",
      }),
    );
    expect(
      within(panel()).getByText(/A new image is generated after you approve. It costs 5 credits./),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => {
      expect(api.updateStoryboard).toHaveBeenCalled();
    });
    expect(heroSelection()).toEqual({ kind: "regenerate" });
    expect(savedContent().version).toBe(3);
  });

  it("picks stock media with provider attribution and saves it", async () => {
    const user = userEvent.setup();
    editor();
    await user.click(
      within(panel()).getByRole("button", { name: "Choose stock media for scene 1, photo 1" }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Choose a stock photo for scene 1" });
    await waitFor(() => {
      expect(mediaApi.searchStock).toHaveBeenCalledWith({
        q: "A tidy desk with a laptop",
        kind: "photo",
        orientation: "landscape",
        page: 1,
      });
    });
    expect(
      await within(dialog).findByRole("link", { name: "Photos provided by Pexels" }),
    ).toHaveAttribute("href", "https://www.pexels.com/");
    expect(
      within(dialog).getByRole("link", { name: "Images and videos from Pixabay" }),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("link", { name: "Photo by Jane Lens on Pexels" }),
    ).toHaveAttribute("rel", "noopener noreferrer");
    const search = within(dialog).getByRole("textbox", { name: "Search stock media" });
    await user.clear(search);
    await user.type(search, "laptop desk{Enter}");
    await waitFor(() => {
      expect(mediaApi.searchStock).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: "laptop desk", page: 1 }),
      );
    });
    expect(api.updateStoryboard).not.toHaveBeenCalled();
    await user.click(
      await within(dialog).findByRole("button", {
        name: "Use this photo by Jane Lens from Pexels",
      }),
    );
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(mediaApi.resolveStock).toHaveBeenCalledWith({
      provider: "pexels",
      stockId: "12345",
      kind: "photo",
    });
    expect(
      within(panel()).getByText("Stock media chosen: Photo by Jane Lens on Pexels."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => {
      expect(api.updateStoryboard).toHaveBeenCalled();
    });
    expect(heroSelection()).toEqual({ kind: "stock", provider: "pexels", stockId: "12345" });
  });

  it("shows why stock media could not be searched", async () => {
    const user = userEvent.setup();
    mediaApi.searchStock.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 503,
        code: "stock_unavailable",
        title: "Down",
        detail: null,
      }),
    );
    editor();
    await user.click(
      within(panel()).getByRole("button", { name: "Choose stock media for scene 1, photo 1" }),
    );
    expect(
      await screen.findByText("Stock media is not available right now. Try again later."),
    ).toBeInTheDocument();
  });

  it("uploads an image only with the rights attestation", async () => {
    const user = userEvent.setup();
    editor();
    await user.click(
      await within(panel()).findByRole("button", { name: "Upload your own for scene 1, photo 1" }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Upload an image for scene 1" });
    await user.click(within(dialog).getByRole("button", { name: "Upload image" }));
    expect(await within(dialog).findByText("Choose an image to upload.")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Confirm that you have the rights to use this image."),
    ).toBeInTheDocument();
    const file = new File(["png"], "chart.png", { type: "image/png" });
    await user.upload(within(dialog).getByLabelText("Image file"), file);
    await user.click(within(dialog).getByRole("checkbox", { name: /I own this image/ }));
    await user.click(within(dialog).getByRole("button", { name: "Upload image" }));
    await waitFor(() => {
      expect(mediaApi.uploadSceneImage).toHaveBeenCalledWith({ file, rightsAttested: true });
    });
    expect(api.updateStoryboard).not.toHaveBeenCalled();
    expect(await within(panel()).findByText("Your uploaded image is used.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => {
      expect(api.updateStoryboard).toHaveBeenCalled();
    });
    expect(heroSelection()).toEqual({ kind: "upload", assetId: ASSET_ID });
  });

  it("explains a refused upload", async () => {
    const user = userEvent.setup();
    mediaApi.uploadSceneImage.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 422,
        code: "upload_malware_detected",
        title: "Bad",
        detail: null,
      }),
    );
    editor();
    await user.click(
      await within(panel()).findByRole("button", { name: "Upload your own for scene 1, photo 1" }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.upload(
      within(dialog).getByLabelText("Image file"),
      new File(["png"], "a.png", { type: "image/png" }),
    );
    await user.click(within(dialog).getByRole("checkbox", { name: /I own this image/ }));
    await user.click(within(dialog).getByRole("button", { name: "Upload image" }));
    expect(await within(dialog).findByText(/did not pass the security scan/)).toBeInTheDocument();
  });

  it("removes the image and goes back to the automatic choice", async () => {
    const user = userEvent.setup();
    editor();
    await user.click(
      within(panel()).getByRole("button", { name: "Remove image for scene 1, photo 1" }),
    );
    expect(
      within(panel()).getByText("No image. This part of the scene is drawn in code."),
    ).toBeInTheDocument();
    await user.click(
      within(panel()).getByRole("button", { name: "Let Motionile choose for scene 1, photo 1" }),
    );
    expect(within(panel()).queryByText(/drawn in code/)).not.toBeInTheDocument();
  });

  it("hides uploads when they are turned off", async () => {
    platformApi.publicSettings.mockResolvedValue(settings({ "media.uploads_enabled": false }));
    editor();
    await waitFor(() => {
      expect(platformApi.publicSettings).toHaveBeenCalled();
    });
    expect(
      within(panel()).queryByRole("button", { name: /Upload your own/ }),
    ).not.toBeInTheDocument();
  });
});

describe("claims list", () => {
  it("lists every claim with its source and scenes", async () => {
    editor();
    const section = screen.getByRole("region", { name: "Claims and their sources" });
    expect(within(section).getByText("Used by 2,000 teams")).toBeInTheDocument();
    expect(within(section).getByText(/What you entered/)).toBeInTheDocument();
    expect(await within(section).findByText(/Flowboard benchmarks/)).toBeInTheDocument();
    expect(within(section).getByText(/Used in scenes 2 and 3/)).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "news.example" })).toHaveAttribute(
      "href",
      "https://news.example/story",
    );
  });

  it("says when a promotional storyboard states no claims and hides for plain types", () => {
    const { rerender } = renderWithQuery(
      <ClaimsList claims={[]} sceneOrder={["s1"]} promotional sources={[]} />,
    );
    expect(screen.getByText(/states no figures, endorsements or quotations/)).toBeInTheDocument();
    rerender(<ClaimsList claims={[]} sceneOrder={["s1"]} promotional={false} sources={[]} />);
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
  });
});

describe("storyboard@3 helpers", () => {
  it("keeps media requests and drops claims that lose all their scenes", () => {
    const view = v3View();
    const draft = toDraft(view.content);
    expect(nth(draft.scenes, 0).media).toEqual([
      { requestId: "hero", kind: "auto", provider: null, stockId: null, assetId: null },
    ]);
    const trimmed = { ...draft, scenes: [nth(draft.scenes, 0), nth(draft.scenes, 1)] };
    const saved = toStoryboard(view.content, trimmed);
    expect(saved.version).toBe(3);
    if (saved.version !== 3) {
      return;
    }
    expect(saved.scenes[0]?.mediaRequests).toEqual([heroRequest]);
    expect(saved.claims?.map((claim) => [claim.id, claim.sceneIds])).toEqual([
      ["teams", ["s1"]],
      ["speed", ["s2"]],
    ]);
  });

  it("merges only changed selections and keeps a description override", () => {
    const withOverride: MediaRequest = {
      ...heroRequest,
      selection: { kind: "auto", descriptionOverride: "A bright desk" },
    };
    expect(
      mergeMediaRequests(
        [withOverride],
        [{ requestId: "hero", kind: "none", provider: null, stockId: null, assetId: null }],
      ),
    ).toEqual([
      { ...heroRequest, selection: { kind: "none", descriptionOverride: "A bright desk" } },
    ]);
    expect(
      keepClaims([{ id: "a", text: "x", source: "user_input", sceneIds: ["s9"] }], new Set(["s1"])),
    ).toEqual([]);
  });

  it("maps roles and aspects to stock searches", () => {
    expect(stockKindOf({ role: "b-roll" })).toBe("video");
    expect(stockKindOf({ role: "photo" })).toBe("photo");
    expect(orientationOf(["9:16"])).toBe("portrait");
    expect(orientationOf(["1:1"])).toBe("square");
    expect(orientationOf(["16:9", "1:1"])).toBe("landscape");
    expect(isStockPreviewHost("https://cdn.pixabay.com/photo/1.jpg")).toBe(true);
    expect(isStockPreviewHost("https://evil.example/1.jpg")).toBe(false);
  });
});
