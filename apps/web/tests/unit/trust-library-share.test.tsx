import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { contentCredentialsNote } from "@/features/library/ai-disclosure";
import { SharedDisclosure } from "@/features/library/components/shared-disclosure";
import { VideoCredits } from "@/features/library/components/video-credits";
import {
  hasMediaCredits,
  mediaCreditsFrom,
  mediaCreditsFromList,
} from "@/features/library/media-credits";
import type { JobMedia, MediaCredit } from "@/features/library/types/library.types";

import { landscape, portrait } from "./library-fixtures";
import { JOB_ID, libraryItem } from "./library-list-fixtures";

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

const stockCredit = (overrides: Partial<MediaCredit> = {}): MediaCredit => ({
  provider: "pixabay",
  generated: false,
  authorName: "Lena",
  authorUrl: "https://pixabay.com/users/lena-1/",
  pageUrl: "https://pixabay.com/photos/1",
  licenseName: "Pixabay Content License",
  licenseUrl: "https://pixabay.com/service/license-summary/",
  ...overrides,
});

const generatedCredit = (provider: string): MediaCredit => ({
  provider,
  generated: true,
  authorName: null,
  authorUrl: null,
  pageUrl: null,
  licenseName: null,
  licenseUrl: null,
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

  it("builds credits from the list of a library item or share page", () => {
    const credits = mediaCreditsFromList([
      stockCredit(),
      stockCredit({ provider: "pexels", pageUrl: null, authorUrl: null }),
      generatedCredit("openai"),
      generatedCredit("openai"),
      generatedCredit("bfl"),
    ]);

    expect(credits.stock.map((item) => item.attribution)).toEqual([
      "Licensed stock media from Pixabay",
      "Licensed stock media from Pexels",
    ]);
    expect(credits.stock[1]).toMatchObject({ page: null, author: { text: "Lena", href: null } });
    expect(credits.other).toEqual([
      "Images or clips generated with AI by OpenAI",
      "Images or clips generated with AI by Black Forest Labs",
    ]);
    expect(credits.providerLinks.map((link) => link.text)).toEqual([
      "Images and videos from Pixabay",
      "Photos provided by Pexels",
    ]);
    expect(hasMediaCredits(mediaCreditsFromList([]))).toBe(false);
  });

  it("mentions content credentials only for verified files and says when they are untrusted", () => {
    expect(contentCredentialsNote([{ status: "unsigned", trust: null }])).toBeNull();
    expect(contentCredentialsNote([{ status: "failed", trust: null }])).toBeNull();
    expect(contentCredentialsNote([{ status: "verified", trust: "trusted" }])).toBe(
      "The video files carry Content Credentials (C2PA), a signed record that says they were made with AI.",
    );
    expect(
      contentCredentialsNote([
        { status: "verified", trust: "trusted" },
        { status: "verified", trust: "untrusted" },
      ]),
    ).toContain("valid, untrusted");
  });
});

describe("library video credits", () => {
  it("shows the disclosure, the credentials note, the credits and a link to the video page", () => {
    render(
      <VideoCredits
        item={libraryItem({
          aiDisclosure: "realistic_synthetic",
          mediaCredits: [stockCredit(), generatedCredit("openai")],
        })}
      />,
    );

    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(within(section).getByText("Contains realistic AI media")).toBeVisible();
    expect(section).toHaveTextContent("it contains realistic AI-generated media");
    expect(section).toHaveTextContent("Content Credentials (C2PA)");
    expect(within(section).getByRole("link", { name: "Lena" })).toHaveAttribute(
      "href",
      "https://pixabay.com/users/lena-1/",
    );
    expect(
      within(section).getByRole("link", { name: "Images and videos from Pixabay" }),
    ).toHaveAttribute("href", "https://pixabay.com/");
    expect(within(section).getByText("Images or clips generated with AI by OpenAI")).toBeVisible();
    expect(
      within(section).getByRole("link", { name: "See how this video was made" }),
    ).toHaveAttribute("href", `/jobs/${JOB_ID}`);
  });

  it("leaves out the credentials note and credits when there are none", () => {
    render(
      <VideoCredits
        item={libraryItem({
          renditions: [
            { ...landscape, contentCredentials: { status: "unsigned", trust: null } },
            { ...portrait, contentCredentials: { status: "failed", trust: null } },
          ],
        })}
      />,
    );

    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(section).toHaveTextContent("It contains no realistic AI-generated photos");
    expect(section).not.toHaveTextContent("Content Credentials");
    expect(within(section).queryByText("Media credits")).not.toBeInTheDocument();
  });
});

describe("shared video disclosure", () => {
  it("tells viewers how AI was used and credits the media and the music", () => {
    render(
      <SharedDisclosure
        disclosure="ai_assisted"
        mediaCredits={[stockCredit()]}
        musicAttribution="Quiet Orbit by Ada (CC BY 4.0)"
      />,
    );

    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(section).toHaveTextContent("This video was made with AI");
    expect(within(section).queryByText("Contains realistic AI media")).not.toBeInTheDocument();
    expect(within(section).getByRole("list", { name: "Stock media credits" })).toBeVisible();
    expect(within(section).getByText("Music: Quiet Orbit by Ada (CC BY 4.0)")).toBeVisible();
  });

  it("reads a missing disclosure as AI-assisted and leaves out empty sections", () => {
    render(<SharedDisclosure disclosure={null} mediaCredits={[]} musicAttribution={null} />);

    expect(screen.getByRole("region", { name: "Made with AI" })).toHaveTextContent(
      "It contains no realistic AI-generated photos",
    );
    expect(screen.queryByText(/^Music:/)).not.toBeInTheDocument();
    expect(screen.queryByText("Media credits")).not.toBeInTheDocument();
  });
});
