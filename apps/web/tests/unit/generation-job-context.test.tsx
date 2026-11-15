import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { JobView } from "@/features/generation/components/job-view";
import { useJobUiStore } from "@/features/generation/store/job-ui.store";
import { ApiError } from "@/lib/api/api-error";

import { JOB_ID, jobDetail, storyboardView, styles } from "./generation-fixtures";
import { rendition } from "./library-fixtures";
import { renderWithQuery } from "./render-with-query";
import { nth } from "./test-helpers";

const sse = vi.hoisted(() => ({ fetchEventSource: vi.fn() }));
const api = vi.hoisted(() => ({
  getJob: vi.fn(),
  getStoryboard: vi.fn(),
  cancelJob: vi.fn(),
  deleteJob: vi.fn(),
  reviseJob: vi.fn(),
  listStyles: vi.fn(),
  updateStoryboard: vi.fn(),
  approveJob: vi.fn(),
  regenerateStoryboard: vi.fn(),
  submitFeedback: vi.fn(),
}));
const libraryApi = vi.hoisted(() => ({ listRenditions: vi.fn() }));
const platformApi = vi.hoisted(() => ({ evaluatedFlags: vi.fn(), publicSettings: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));

vi.mock("@microsoft/fetch-event-source", () => ({ fetchEventSource: sse.fetchEventSource }));
vi.mock("@/features/generation/api/generation.api", () => api);
vi.mock("@/features/library/api/library.api", () => libraryApi);
vi.mock("@/features/platform/api/platform.api", () => platformApi);
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/features/onboarding/api/onboarding.api", () => ({
  readOnboarding: () =>
    Promise.resolve({ tourStarted: false, tourDismissed: false, welcomeDismissedFor: null }),
  updateOnboarding: () =>
    Promise.resolve({ tourStarted: true, tourDismissed: false, welcomeDismissedFor: null }),
}));
vi.mock("@/features/library/components/render-player", () => ({
  RenderPlayer: ({ renderId }: { renderId: string }) => (
    <div role="region" aria-label="Video player">{`Player ${renderId}`}</div>
  ),
}));
vi.mock("@/features/library/components/share-link-dialog", () => ({
  ShareLinkDialog: () => <button type="button">Share</button>,
}));

const CHUNK_ONE = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc001";
const CHUNK_TWO = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc002";
const SOURCE_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dd001";
const MEMORY_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dd002";

const open = () => renderWithQuery(<JobView jobId={JOB_ID} />);

beforeEach(() => {
  vi.clearAllMocks();
  useJobUiStore.getState().reset();
  sse.fetchEventSource.mockImplementation(() => new Promise<void>(() => undefined));
  api.getJob.mockResolvedValue(jobDetail());
  api.getStoryboard.mockResolvedValue(storyboardView());
  api.listStyles.mockResolvedValue({ items: styles });
  libraryApi.listRenditions.mockResolvedValue({ items: [rendition()] });
  platformApi.evaluatedFlags.mockResolvedValue({ flags: {} });
});

describe("used in this video", () => {
  it("lists memories, library sources, web pages and skills", async () => {
    api.getJob.mockResolvedValue(
      jobDetail({
        usedMemories: [{ id: MEMORY_ID, kind: "preference", content: "Prefers short sentences" }],
        usedSources: [
          {
            kind: "url",
            sourceId: SOURCE_ID,
            title: "How DNS works",
            uri: "https://example.com/dns",
          },
          { kind: "document", sourceId: null, title: "Lecture notes", uri: null },
          {
            kind: "web",
            sourceId: null,
            title: "Caching explained",
            uri: "https://www.example.org/caching",
          },
        ],
        usedSkills: [
          {
            name: "kinetic-explainer",
            slug: "kinetic-explainer",
            version: 2,
            layer: "visual",
            selection: "pinned",
            isUser: true,
          },
          {
            name: "Flow diagram",
            slug: "flow-diagram",
            version: 1,
            layer: "visual",
            selection: "routed",
            isUser: false,
          },
        ],
        webSearch: { mode: "on", searched: true, pages: 1 },
      }),
    );
    open();
    const panel = await screen.findByRole("region", { name: "Used in this video" });
    expect(within(panel).getByRole("list", { name: "Memories used" })).toHaveTextContent(
      "Prefers short sentences",
    );
    const library = within(panel).getByRole("list", { name: "Library sources used" });
    expect(within(library).getByRole("link", { name: "How DNS works" })).toHaveAttribute(
      "href",
      "https://example.com/dns",
    );
    expect(within(library).getByText("Lecture notes")).toBeInTheDocument();
    expect(within(library).getByText("No longer in your library")).toBeInTheDocument();
    const web = within(panel).getByRole("list", { name: "Web pages used" });
    expect(within(web).getByRole("link", { name: "Caching explained" })).toHaveAttribute(
      "rel",
      "noopener noreferrer",
    );
    expect(within(web).getByText("example.org")).toBeInTheDocument();
    expect(within(panel).getByText("Web search ran and found 1 page.")).toBeInTheDocument();
    const skills = within(panel).getByRole("list", { name: "Skills used" });
    const own = within(skills).getByText("kinetic-explainer").closest("li");
    expect(own).toHaveTextContent("Your skill");
    expect(own).toHaveTextContent("version 2");
    expect(within(skills).getByText("Flow diagram").closest("li")).not.toHaveTextContent(
      "Your skill",
    );
  });

  it("handles empty and dangling entries without breaking", async () => {
    api.getJob.mockResolvedValue(
      jobDetail({
        usedSources: [{ kind: "web", sourceId: null, title: "", uri: "javascript:alert(1)" }],
        webSearch: { mode: "off", searched: false, pages: 0 },
      }),
    );
    open();
    const panel = await screen.findByRole("region", { name: "Used in this video" });
    expect(within(panel).getByText("No memories were used.")).toBeInTheDocument();
    expect(within(panel).getByText("No skills were used.")).toBeInTheDocument();
    expect(within(panel).getByText("Web search was off.")).toBeInTheDocument();
    expect(within(panel).getByText("Untitled source")).toBeInTheDocument();
    expect(within(panel).queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("citations", () => {
  const citations = [
    {
      sceneId: "s1",
      citations: [
        {
          chunkId: CHUNK_ONE,
          sourceTitle: "How DNS works",
          sourceUri: "https://example.com/dns",
          heading: "Caching",
          excerpt: "Answers are cached until the time to live expires.",
        },
      ],
    },
    {
      sceneId: "s3",
      citations: [
        {
          chunkId: CHUNK_TWO,
          sourceTitle: "How DNS works",
          sourceUri: "https://example.com/dns",
          heading: null,
          excerpt: "A recursive resolver walks the hierarchy.",
        },
        {
          chunkId: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc003",
          sourceTitle: "Private notes",
          sourceUri: null,
          heading: null,
          excerpt: "Notes without an address.",
        },
      ],
    },
  ];

  it("shows chips per scene and opens the excerpt with a link", async () => {
    const user = userEvent.setup();
    api.getJob.mockResolvedValue(jobDetail({ citations }));
    open();
    const section = await screen.findByRole("region", { name: "Sources by scene" });
    const byScene = within(section).getByRole("list", { name: "Citations by scene" });
    const first = nth(within(byScene).getAllByRole("listitem"), 0);
    expect(within(first).getByText("Scene 1")).toBeInTheDocument();
    expect(within(byScene).getByText("Scene 3")).toBeInTheDocument();

    await user.click(within(first).getByRole("button", { name: "How DNS works" }));
    const popover = await screen.findByRole("dialog", { name: "Source: How DNS works" });
    expect(popover).toHaveTextContent("Answers are cached until the time to live expires.");
    expect(popover).toHaveTextContent("Caching");
    expect(within(popover).getByRole("link", { name: "Open example.com" })).toHaveAttribute(
      "href",
      "https://example.com/dns",
    );
  });

  it("lists every cited source once and tolerates sources without an address", async () => {
    api.getJob.mockResolvedValue(jobDetail({ citations }));
    open();
    const list = await screen.findByRole("list", { name: "Sources cited" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(within(list).getByRole("link", { name: "How DNS works" })).toBeInTheDocument();
    expect(within(list).getByText("Private notes")).toBeInTheDocument();
    expect(within(list).getByText("No web address")).toBeInTheDocument();
  });

  it("shows no citations section when the video cites nothing", async () => {
    open();
    await screen.findByRole("heading", { name: "Your video" });
    expect(screen.queryByRole("region", { name: "Sources by scene" })).not.toBeInTheDocument();
  });
});

describe("feedback", () => {
  const saved = {
    rating: 4,
    tags: ["clear", "accurate"],
    comment: "Nice pacing",
    createdAt: "2026-10-26T10:00:00Z",
    updatedAt: "2026-10-26T10:00:00Z",
  };

  it("submits a rating, tags and a comment", async () => {
    const user = userEvent.setup();
    api.submitFeedback.mockResolvedValue({
      ...saved,
      rating: 5,
      tags: ["clear"],
      comment: "Great",
    });
    open();
    const form = await screen.findByRole("form", { name: "Video feedback" });
    await user.click(within(form).getByRole("radio", { name: "5 out of 5" }));
    await user.click(within(form).getByRole("button", { name: "Clear" }));
    expect(within(form).getByRole("button", { name: "Clear" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.type(within(form).getByRole("textbox", { name: "Comment (optional)" }), "Great");
    await user.click(within(form).getByRole("button", { name: "Send feedback" }));
    await waitFor(() => {
      expect(api.submitFeedback).toHaveBeenCalledWith(JOB_ID, {
        rating: 5,
        tags: ["clear"],
        comment: "Great",
      });
    });
    expect(await within(form).findByText("Thanks, your feedback was saved.")).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Update feedback" })).toBeInTheDocument();
  });

  it("asks for a rating before sending and omits an empty comment", async () => {
    const user = userEvent.setup();
    api.submitFeedback.mockResolvedValue({ ...saved, rating: 2, tags: [], comment: null });
    open();
    const form = await screen.findByRole("form", { name: "Video feedback" });
    await user.click(within(form).getByRole("button", { name: "Send feedback" }));
    expect(await within(form).findByText("Choose a rating from 1 to 5.")).toBeInTheDocument();
    expect(api.submitFeedback).not.toHaveBeenCalled();
    await user.click(within(form).getByRole("radio", { name: "2 out of 5" }));
    await user.click(within(form).getByRole("button", { name: "Send feedback" }));
    await waitFor(() => {
      expect(api.submitFeedback).toHaveBeenCalledWith(JOB_ID, {
        rating: 2,
        tags: [],
        comment: null,
      });
    });
  });

  it("shows previous feedback and updates it", async () => {
    const user = userEvent.setup();
    api.getJob.mockResolvedValue(jobDetail({ feedback: saved }));
    api.submitFeedback.mockResolvedValue({ ...saved, rating: 3 });
    open();
    const form = await screen.findByRole("form", { name: "Video feedback" });
    expect(screen.getByText(/You rated this video 4 out of 5/)).toBeInTheDocument();
    expect(within(form).getByRole("radio", { name: "4 out of 5" })).toBeChecked();
    expect(within(form).getByRole("button", { name: "Clear" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(form).getByRole("textbox", { name: "Comment (optional)" })).toHaveValue(
      "Nice pacing",
    );
    await user.click(within(form).getByRole("radio", { name: "3 out of 5" }));
    await user.click(within(form).getByRole("button", { name: "Update feedback" }));
    await waitFor(() => {
      expect(api.submitFeedback).toHaveBeenCalledWith(JOB_ID, {
        rating: 3,
        tags: ["clear", "accurate"],
        comment: "Nice pacing",
      });
    });
  });

  it("rejects a comment over 1000 characters", async () => {
    const user = userEvent.setup();
    open();
    const form = await screen.findByRole("form", { name: "Video feedback" });
    await user.click(within(form).getByRole("radio", { name: "1 out of 5" }));
    const comment = within(form).getByRole("textbox", { name: "Comment (optional)" });
    await user.click(comment);
    await user.paste("x".repeat(1001));
    await user.click(within(form).getByRole("button", { name: "Send feedback" }));
    expect(
      await within(form).findByText("Keep the comment under 1,000 characters."),
    ).toBeInTheDocument();
    expect(api.submitFeedback).not.toHaveBeenCalled();
  });

  it("explains a refusal from the server", async () => {
    const user = userEvent.setup();
    api.submitFeedback.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 409,
        code: "feedback_not_allowed",
        title: "Not allowed",
        detail: null,
      }),
    );
    open();
    const form = await screen.findByRole("form", { name: "Video feedback" });
    await user.click(within(form).getByRole("radio", { name: "5 out of 5" }));
    await user.click(within(form).getByRole("button", { name: "Send feedback" }));
    expect(
      await within(form).findByText("You can leave feedback once the video has finished."),
    ).toBeInTheDocument();
  });

  it("is not offered while the video is still being made", async () => {
    api.getJob.mockResolvedValue(
      jobDetail({ status: "rendering", currentStage: "render", renderId: null }),
    );
    open();
    await screen.findByRole("list", { name: "Video stages" });
    expect(screen.queryByRole("form", { name: "Video feedback" })).not.toBeInTheDocument();
  });
});

describe("revising keeps the parent's options", () => {
  it("sends no option overrides unless they are edited and says what is carried over", async () => {
    const user = userEvent.setup();
    const detail = jobDetail();
    api.getJob.mockResolvedValue({
      ...detail,
      options: { ...detail.options, sourceIds: [SOURCE_ID], webSearch: "on" },
    });
    api.reviseJob.mockResolvedValue(detail);
    open();
    await user.click(await screen.findByRole("button", { name: "Revise" }));
    const dialog = await screen.findByRole("dialog", { name: "Revise this video" });
    expect(
      within(dialog).getByText(/keeps this video's sources, web search setting and pinned skills/),
    ).toBeInTheDocument();
    await user.type(
      within(dialog).getByRole("textbox", { name: "What should change?" }),
      "Add an example",
    );
    await user.click(within(dialog).getByRole("button", { name: "Start revision" }));
    await waitFor(() => {
      expect(api.reviseJob).toHaveBeenCalled();
    });
    const sent = (api.reviseJob.mock.calls[0]?.[1] as { body: Record<string, unknown> }).body;
    expect(sent).toEqual({ instructions: "Add an example" });
  });
});
