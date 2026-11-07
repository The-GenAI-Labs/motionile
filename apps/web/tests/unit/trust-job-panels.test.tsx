import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CreditsSection } from "@/features/generation/components/credits-section";
import { DisclosurePanel } from "@/features/generation/components/disclosure-panel";
import { HeldPanel } from "@/features/generation/components/held-panel";
import { applyEventToJob, REFRESH_EVENT_TYPES } from "@/features/generation/job-cache";
import type { CachedJob, JobDetail } from "@/features/generation/types/generation.types";
import type { JobMedia } from "@/features/library/types/library.types";
import { guideStageForStatus } from "@/features/onboarding/schemas/onboarding.schema";
import { formatDateTime } from "@/lib/utils/format";

import { event, job, JOB_ID, jobDetail } from "./generation-fixtures";
import { renderWithQuery } from "./render-with-query";

const mediaApi = vi.hoisted(() => ({ listJobMedia: vi.fn() }));

vi.mock("@/features/generation/api/scene-media.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...mediaApi,
}));

type MediaSummary = NonNullable<JobDetail["mediaSummary"]>;

const mediaSummary = (overrides: Partial<MediaSummary> = {}): MediaSummary => ({
  option: "auto",
  generatedImagesReserved: 4,
  requested: 3,
  ready: 3,
  fallback: 0,
  generated: 1,
  stock: 1,
  uploaded: 1,
  items: [],
  ...overrides,
});

const completed = (overrides: Partial<JobDetail> = {}): CachedJob =>
  jobDetail({ aiDisclosure: "ai_assisted", ...overrides });

const jobMedia = (): JobMedia => ({
  items: [
    {
      id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df001",
      sceneId: "s1",
      requestId: "bg",
      position: 0,
      role: "photo",
      status: "ready",
      source: "stock",
      kind: "image",
      aiGenerated: false,
      credit: {
        source: "stock",
        provider: "pexels",
        attribution: "Photo by Ada Byron on Pexels",
        authorName: "Ada Byron",
        authorUrl: "https://www.pexels.com/@ada",
        pageUrl: "https://www.pexels.com/photo/123",
        licenseName: "Pexels License",
        licenseUrl: "https://www.pexels.com/license/",
      },
    },
    {
      id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df002",
      sceneId: "s2",
      requestId: "art",
      position: 0,
      role: "illustration",
      status: "ready",
      source: "generated",
      kind: "image",
      aiGenerated: true,
      credit: { source: "generated", provider: "openai" },
    },
    {
      id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df003",
      sceneId: "s3",
      requestId: "clip",
      position: 0,
      role: "b-roll",
      status: "ready",
      source: "generated",
      kind: "sequence",
      aiGenerated: true,
      credit: { source: "generated", provider: "fake" },
    },
    {
      id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df004",
      sceneId: "s4",
      requestId: "mine",
      position: 0,
      role: "photo",
      status: "ready",
      source: "user_upload",
      kind: "image",
      aiGenerated: false,
      credit: { source: "user_upload", authorUrl: "javascript:alert(1)", authorName: "Me" },
    },
    {
      id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8df005",
      sceneId: "s5",
      requestId: "lost",
      position: 0,
      role: "photo",
      status: "fallback",
      source: null,
      aiGenerated: false,
      failureCode: "media_unavailable",
    },
  ],
  credits: ["Photo by Ada Byron on Pexels"],
  attributionLinks: [
    { provider: "pexels", text: "Photos provided by Pexels", url: "https://www.pexels.com" },
  ],
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe("held state", () => {
  it("explains the safety review, the held credits and the deadline", () => {
    const held = job({
      status: "held",
      hold: {
        reason: "safety_review",
        heldAt: "2026-11-05T10:00:00Z",
        expiresAt: "2026-11-07T10:00:00Z",
      },
    });
    render(<HeldPanel job={held} />);

    expect(screen.getByRole("heading", { name: "Waiting for a safety review" })).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(
      "A person on the Motionile safety team is checking this request",
    );
    expect(
      screen.getByText(
        "The 145 credits held for this video are returned if the request is not approved.",
      ),
    ).toBeVisible();
    expect(
      screen.getByText(
        `If the review is not finished by ${formatDateTime("2026-11-07T10:00:00Z")}, the video is stopped and the credits are returned.`,
      ),
    ).toBeVisible();
  });

  it("moves a cached job into and out of the hold from the event stream", () => {
    const running = job({ status: "planning" });
    const held = applyEventToJob(running, event("job.held", { resumeTo: "voicing" }));
    expect(held.status).toBe("held");
    expect(applyEventToJob(held, event("job.released", { resumeTo: "voicing" }))).toMatchObject({
      status: "voicing",
      hold: null,
    });
    expect(applyEventToJob(held, event("job.released", {})).status).toBe("planning");
    expect(REFRESH_EVENT_TYPES.has("job.held")).toBe(true);
    expect(REFRESH_EVENT_TYPES.has("job.released")).toBe(true);
    expect(guideStageForStatus("held")).toBeNull();
  });
});

describe("made with AI details", () => {
  it("describes an AI-assisted video and what made it", () => {
    render(
      <DisclosurePanel
        job={completed({ mediaSummary: mediaSummary() })}
        credentialsNote="The video files carry Content Credentials (C2PA)."
      />,
    );

    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(within(section).queryByText("Contains realistic AI media")).not.toBeInTheDocument();
    expect(section).toHaveTextContent(
      "It contains no realistic AI-generated photos, video clips or cloned voices.",
    );
    const facts = within(section).getByRole("list", { name: "How AI was used" });
    expect(
      within(facts)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Script and storyboard written with AI",
      "Narration in a synthetic built-in voice",
      "1 scene image or clip generated with AI",
      "1 licensed stock photo or video",
      "1 image you uploaded",
    ]);
    expect(section).toHaveTextContent("Content Credentials (C2PA)");
  });

  it("flags realistic AI media and a cloned voice", () => {
    const base = completed();
    render(
      <DisclosurePanel
        credentialsNote={null}
        job={{
          ...base,
          aiDisclosure: "realistic_synthetic",
          options: { ...base.options, voiceIsCloned: true },
        }}
      />,
    );

    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(within(section).getByText("Contains realistic AI media")).toBeVisible();
    expect(section).toHaveTextContent(
      "It also contains realistic AI-generated media, so it is always labelled as made with AI when you publish it.",
    );
    expect(within(section).getByText("Narration in your cloned voice")).toBeVisible();
  });

  it("reads a missing disclosure as AI-assisted", () => {
    render(<DisclosurePanel job={completed({ aiDisclosure: null })} credentialsNote={null} />);
    const section = screen.getByRole("region", { name: "Made with AI" });
    expect(section).toHaveTextContent("It contains no realistic AI-generated photos");
    expect(section).not.toHaveTextContent("Content Credentials");
  });
});

describe("media credits", () => {
  it("lists stock credits with safe links, generated media and the provider links", async () => {
    mediaApi.listJobMedia.mockResolvedValue(jobMedia());
    renderWithQuery(<CreditsSection job={completed({ mediaSummary: mediaSummary() })} />);

    const section = await screen.findByRole("region", { name: "Media credits" });
    const stock = await within(section).findByRole("list", { name: "Stock media credits" });
    expect(within(stock).getByText("Photo by Ada Byron on Pexels")).toBeVisible();
    expect(within(stock).getByRole("link", { name: "Ada Byron" })).toHaveAttribute(
      "href",
      "https://www.pexels.com/@ada",
    );
    expect(within(stock).getByRole("link", { name: "View on Pexels" })).toHaveAttribute(
      "href",
      "https://www.pexels.com/photo/123",
    );
    expect(within(stock).getByRole("link", { name: "Pexels License" })).toHaveAttribute(
      "rel",
      "noopener noreferrer",
    );
    const other = within(section).getByRole("list", { name: "Other scene media" });
    expect(
      within(other)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "1 image generated with AI",
      "1 video clip generated with AI",
      "1 image you uploaded",
    ]);
    expect(
      within(section).getByRole("link", { name: "Photos provided by Pexels" }),
    ).toHaveAttribute("href", "https://www.pexels.com");
    expect(within(section).queryByRole("link", { name: "Me" })).not.toBeInTheDocument();
    expect(mediaApi.listJobMedia).toHaveBeenCalledWith(JOB_ID);
  });

  it("does not load credits for a video without scene media", () => {
    renderWithQuery(<CreditsSection job={completed()} />);

    expect(screen.queryByRole("region", { name: "Media credits" })).not.toBeInTheDocument();
    expect(mediaApi.listJobMedia).not.toHaveBeenCalled();
  });

  it("offers a retry when the credits cannot be loaded", async () => {
    const user = userEvent.setup();
    mediaApi.listJobMedia.mockRejectedValueOnce(new Error("offline"));
    mediaApi.listJobMedia.mockResolvedValue(jobMedia());
    renderWithQuery(<CreditsSection job={completed({ mediaSummary: mediaSummary() })} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The media credits could not be loaded.",
    );
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "Stock media credits" })).toBeVisible();
  });
});
