import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SharedDisclosure } from "@/features/library/components/shared-disclosure";
import { VideoCredits } from "@/features/library/components/video-credits";
import { hasMediaCredits, mediaCreditsFrom } from "@/features/library/media-credits";
import type { JobMedia } from "@/features/library/types/library.types";

import { renderWithQuery } from "./render-with-query";

const mediaApi = vi.hoisted(() => ({ listJobMedia: vi.fn() }));

vi.mock("@/features/generation/api/scene-media.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...mediaApi,
}));

const JOB_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8da001";

const pixabay = (id: string, pageUrl: string): JobMedia["items"][number] => ({
  id,
  sceneId: "s1",
  requestId: id.slice(-2),
  position: 0,
  role: "background",
  status: "ready",
  source: "stock",
  kind: "image",
  aiGenerated: false,
  credit: {
    source: "stock",
    provider: "pixabay",
    attribution: null,
    pageUrl,
    licenseName: "Pixabay Content License",
    licenseUrl: "http://pixabay.com/service/license-summary/",
  },
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe("media credits model", () => {
  it("deduplicates stock credits, names the provider and drops links that are not https", () => {
    const credits = mediaCreditsFrom({
      items: [
        pixabay("0197c5a2-1b2c-7d3e-8f40-5a6b7c8df011", "https://pixabay.com/photos/1"),
        pixabay("0197c5a2-1b2c-7d3e-8f40-5a6b7c8df012", "https://pixabay.com/photos/1"),
        {
          ...pixabay("0197c5a2-1b2c-7d3e-8f40-5a6b7c8df013", "ftp://pixabay.com/x"),
          status: "removed",
        },
      ],
      credits: [],
      attributionLinks: [
        { provider: "pixabay", text: "Images and videos from Pixabay", url: "https://pixabay.com" },
        { provider: "pexels", text: "Photos provided by Pexels", url: "javascript:alert(1)" },
      ],
    });

    expect(credits.stock).toHaveLength(1);
    expect(credits.stock[0]).toMatchObject({
      attribution: "Licensed stock media from Pixabay",
      page: { text: "View on Pixabay", href: "https://pixabay.com/photos/1" },
      license: { text: "Pixabay Content License", href: null },
      author: null,
    });
    expect(credits.providerLinks.map((link) => link.provider)).toEqual(["pixabay"]);
    expect(hasMediaCredits(credits)).toBe(true);
    expect(
      hasMediaCredits(mediaCreditsFrom({ items: [], credits: [], attributionLinks: [] })),
    ).toBe(false);
  });
});

describe("library video credits", () => {
  it("says the video was made with AI, lists the credits and links to the video page", async () => {
    mediaApi.listJobMedia.mockResolvedValue({
      items: [pixabay("0197c5a2-1b2c-7d3e-8f40-5a6b7c8df011", "https://pixabay.com/photos/1")],
      credits: [],
      attributionLinks: [
        { provider: "pixabay", text: "Images and videos from Pixabay", url: "https://pixabay.com" },
      ],
    });
    renderWithQuery(<VideoCredits jobId={JOB_ID} />);

    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(section).toHaveTextContent("Motionile wrote the script");
    expect(
      await within(section).findByRole("link", { name: "Images and videos from Pixabay" }),
    ).toHaveAttribute("href", "https://pixabay.com");
    expect(
      within(section).getByRole("link", { name: "See how this video was made" }),
    ).toHaveAttribute("href", `/jobs/${JOB_ID}`);
  });

  it("keeps the disclosure when the credits cannot be loaded", async () => {
    mediaApi.listJobMedia.mockRejectedValue(new Error("offline"));
    renderWithQuery(<VideoCredits jobId={JOB_ID} />);

    expect(
      await screen.findByText(
        "The media credits could not be loaded. They are listed on the video page.",
      ),
    ).toBeVisible();
    expect(screen.getByRole("heading", { name: "Made with AI" })).toBeVisible();
  });
});

describe("shared video disclosure", () => {
  it("tells viewers the video was made with AI and credits the music", () => {
    render(<SharedDisclosure musicAttribution="Quiet Orbit by Ada (CC BY 4.0)" />);

    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(section).toHaveTextContent(
      "Scenes may also use images or clips generated with AI and licensed stock media.",
    );
    expect(section).toHaveTextContent("Content Credentials (C2PA)");
    expect(within(section).getByText("Music: Quiet Orbit by Ada (CC BY 4.0)")).toBeVisible();
  });

  it("leaves out the music line when there is no music", () => {
    render(<SharedDisclosure musicAttribution={null} />);
    expect(screen.queryByText(/^Music:/)).not.toBeInTheDocument();
  });
});
