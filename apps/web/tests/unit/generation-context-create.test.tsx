import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CreateVideoForm } from "@/features/generation/components/create-video-form";
import { ApiError } from "@/lib/api/api-error";

import { formatList } from "./format-fixtures";
import { estimateView, job, styles } from "./generation-fixtures";
import { documentSource, pendingSource, source } from "./knowledge-fixtures";
import { memory, summary as memorySummary } from "./memory-fixtures";
import { renderWithQuery } from "./render-with-query";
import { OTHER_SKILL_ID, SKILL_ID, systemSkill, userSkill } from "./skills-fixtures";

const api = vi.hoisted(() => ({
  listStyles: vi.fn(),
  estimateJob: vi.fn(),
  createJob: vi.fn(),
}));
const topicApi = vi.hoisted(() => ({ resolveTopicReference: vi.fn() }));
const usersApi = vi.hoisted(() => ({ userPreferences: vi.fn() }));
const platformApi = vi.hoisted(() => ({ publicSettings: vi.fn(), evaluatedFlags: vi.fn() }));
const creditsApi = vi.hoisted(() => ({ getWallet: vi.fn() }));
const voicesApi = vi.hoisted(() => ({ listVoices: vi.fn() }));
const catalogApi = vi.hoisted(() => ({ searchCatalog: vi.fn() }));
const memoryApi = vi.hoisted(() => ({ memorySummary: vi.fn(), listMemories: vi.fn() }));
const knowledgeApi = vi.hoisted(() => ({ listSources: vi.fn() }));
const skillsApi = vi.hoisted(() => ({ listSkills: vi.fn() }));
const formatsApi = vi.hoisted(() => ({ listFormats: vi.fn() }));
const brandApi = vi.hoisted(() => ({ listBrandProfiles: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));

vi.mock("@/features/generation/api/generation.api", () => api);
vi.mock("@/features/generation/api/topic-reference.api", () => topicApi);
vi.mock("@/features/users/api/users.api", () => usersApi);
vi.mock("@/features/platform/api/platform.api", () => platformApi);
vi.mock("@/features/credits/api/credits.api", () => creditsApi);
vi.mock("@/features/voices/api/voices.api", () => voicesApi);
vi.mock("@/features/catalog/api/catalog.api", () => catalogApi);
vi.mock("@/features/memory/api/memory.api", () => memoryApi);
vi.mock("@/features/knowledge/api/knowledge.api", () => knowledgeApi);
vi.mock("@/features/skills/api/skills.api", () => skillsApi);
vi.mock("@/features/generation/api/formats.api", () => formatsApi);
vi.mock("@/features/brand/api/brand.api", () => brandApi);
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const preferences = (webSearchDefault: "auto" | "on" | "off" = "auto") => ({
  captionsEnabled: true,
  defaultAspect: "16:9",
  defaultStyle: "minimal-dark",
  defaultVoiceId: null,
  depth: "standard",
  language: "en",
  pace: "normal",
  memoryEnabled: true,
  webSearchDefault,
});

beforeEach(() => {
  vi.clearAllMocks();
  formatsApi.listFormats.mockResolvedValue(formatList);
  brandApi.listBrandProfiles.mockResolvedValue({ items: [], nextCursor: null });
  api.listStyles.mockResolvedValue({ items: styles });
  api.estimateJob.mockResolvedValue(estimateView());
  api.createJob.mockResolvedValue(job());
  topicApi.resolveTopicReference.mockResolvedValue(null);
  usersApi.userPreferences.mockResolvedValue(preferences());
  platformApi.publicSettings.mockResolvedValue({
    settings: {
      "preferences.languages": ["en"],
      "preferences.aspects": ["16:9", "9:16", "1:1"],
    },
  });
  platformApi.evaluatedFlags.mockResolvedValue({ flags: {} });
  creditsApi.getWallet.mockResolvedValue({
    available: 500,
    balance: 500,
    reserved: 0,
    expiringSoon: [],
  });
  voicesApi.listVoices.mockResolvedValue({ items: [], nextCursor: null });
  catalogApi.searchCatalog.mockResolvedValue({ items: [], nextCursor: null });
  memoryApi.memorySummary.mockResolvedValue(memorySummary());
  memoryApi.listMemories.mockResolvedValue({ items: [], nextCursor: null });
  knowledgeApi.listSources.mockResolvedValue({ items: [], nextCursor: null });
  skillsApi.listSkills.mockResolvedValue({ items: [], system: [], nextCursor: null });
});

const openForm = async () => {
  renderWithQuery(<CreateVideoForm topicReference={null} initialQuery="" />);
  await screen.findByRole("form", { name: "Create a video" });
};

const question = () => screen.getByRole("textbox", { name: "What should the video explain?" });

const submitAndRead = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.type(question(), "How does a hash map work?");
  await user.click(screen.getByRole("button", { name: "Create video" }));
  await waitFor(() => {
    expect(api.createJob).toHaveBeenCalled();
  });
  const call = api.createJob.mock.calls[0]?.[0] as {
    request: { options: Record<string, unknown> };
  };
  return call.request.options;
};

describe("sources", () => {
  it("lists only ready sources, limits the choice to ten and links to the library", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 11 }, (_, index) =>
      source({
        id: `0197c5a2-1b2c-7d3e-8f40-5a6b7c8d${String(index).padStart(4, "0")}`,
        title: `Source number ${String(index + 1)}`,
      }),
    );
    knowledgeApi.listSources.mockResolvedValue({
      items: [...many, pendingSource, documentSource],
      nextCursor: null,
    });
    await openForm();
    const group = screen.getByRole("group", { name: "Your sources" });
    expect(
      await within(group).findByRole("checkbox", { name: /Source number 1(?!\d)/ }),
    ).toBeInTheDocument();
    expect(within(group).queryByRole("checkbox", { name: /queued/ })).not.toBeInTheDocument();
    expect(within(group).getByRole("link", { name: "knowledge library" })).toHaveAttribute(
      "href",
      "/knowledge",
    );
    for (let index = 1; index <= 10; index += 1) {
      await user.click(
        within(group).getByRole("checkbox", {
          name: new RegExp(`Source number ${String(index)}(?!\\d)`),
        }),
      );
    }
    expect(within(group).getByText(/10 of 10 selected/)).toBeInTheDocument();
    expect(within(group).getByRole("checkbox", { name: /Source number 11/ })).toBeDisabled();
  });

  it("shows an empty state when no source is ready", async () => {
    await openForm();
    const group = screen.getByRole("group", { name: "Your sources" });
    expect(await within(group).findByText(/You have no ready sources yet/)).toBeInTheDocument();
  });

  it("sends the chosen sources", async () => {
    const user = userEvent.setup();
    knowledgeApi.listSources.mockResolvedValue({ items: [source()], nextCursor: null });
    await openForm();
    await user.click(await screen.findByRole("checkbox", { name: /How DNS works/ }));
    const options = await submitAndRead(user);
    expect(options["sourceIds"]).toEqual([source().id]);
  });

  it("maps a missing source refusal to a message in the picker", async () => {
    const user = userEvent.setup();
    knowledgeApi.listSources.mockResolvedValue({ items: [source()], nextCursor: null });
    api.createJob.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 404,
        code: "knowledge_source_not_found",
        title: "Source not found",
        detail: null,
      }),
    );
    await openForm();
    await user.click(await screen.findByRole("checkbox", { name: /How DNS works/ }));
    await user.type(question(), "How does a hash map work?");
    await user.click(screen.getByRole("button", { name: "Create video" }));
    const group = screen.getByRole("group", { name: "Your sources" });
    expect(await within(group).findByRole("alert")).toHaveTextContent(
      "One of the chosen sources no longer exists",
    );
  });
});

describe("web search and the sources card", () => {
  it("starts from the saved preference and sends the chosen mode", async () => {
    const user = userEvent.setup();
    usersApi.userPreferences.mockResolvedValue(preferences("off"));
    await openForm();
    expect(screen.getByRole("radio", { name: /Never/ })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: /Always/ }));
    await waitFor(() => {
      expect(api.estimateJob).toHaveBeenLastCalledWith(
        expect.objectContaining({ webSearch: "on" }),
      );
    });
    const options = await submitAndRead(user);
    expect(options["webSearch"]).toBe("on");
  });

  it("enables the sources card only when sources or web search are in play", async () => {
    const user = userEvent.setup();
    await openForm();
    const card = screen.getByRole("switch", { name: "Add a sources card" });
    expect(card).toBeEnabled();
    await user.click(screen.getByRole("radio", { name: /Never/ }));
    expect(card).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: /Automatic/ }));
    expect(card).toBeEnabled();
    await user.click(card);
    const options = await submitAndRead(user);
    expect(options["showSourcesCard"]).toBe(true);
  });

  it("never sends the sources card when nothing can be cited", async () => {
    const user = userEvent.setup();
    await openForm();
    await user.click(screen.getByRole("switch", { name: "Add a sources card" }));
    await user.click(screen.getByRole("radio", { name: /Never/ }));
    const options = await submitAndRead(user);
    expect(options["showSourcesCard"]).toBe(false);
  });

  it("explains the premium as an upper bound for automatic mode and shows the preview price", async () => {
    await openForm();
    expect(await screen.findByText(/Includes up to 5 credits for web search/)).toBeInTheDocument();
    expect(screen.getByText(/makes a 10 second preview for 15 credits/)).toBeInTheDocument();
  });

  it("states the exact premium when web search is always on", async () => {
    api.estimateJob.mockResolvedValue(estimateView({ webSearch: "on" }));
    await openForm();
    expect(await screen.findByText("Includes 5 credits for web search.")).toBeInTheDocument();
  });

  it("hides the premium when it is zero", async () => {
    api.estimateJob.mockResolvedValue(
      estimateView({ webSearch: "off", webSearchCredits: 0, credits: 140 }),
    );
    await openForm();
    expect(await screen.findByText("140 credits")).toBeInTheDocument();
    expect(screen.queryByText(/for web search/)).not.toBeInTheDocument();
  });
});

describe("pinned skills", () => {
  it("offers passed enabled skills and built-in ones, enforcing the layer limits", async () => {
    const user = userEvent.setup();
    const visuals = ["alpha", "beta", "gamma", "delta"].map((slug, index) =>
      userSkill({
        id: `0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f81${String(index).padStart(2, "0")}`,
        slug,
        name: slug,
      }),
    );
    skillsApi.listSkills.mockResolvedValue({
      items: [
        ...visuals,
        userSkill({ id: OTHER_SKILL_ID, slug: "off", name: "switched-off", enabled: false }),
        userSkill({ id: SKILL_ID, slug: "unscanned", name: "unscanned", currentVersion: null }),
      ],
      system: [
        systemSkill(),
        systemSkill({
          id: "0198a2b4-7c1d-7e2f-8a3b-4c5d6e7f8196",
          slug: "mono",
          name: "Mono",
          layer: "style",
        }),
      ],
      nextCursor: null,
    });
    await openForm();
    const picker = screen.getByRole("group", { name: "Pinned skills" });
    expect(await within(picker).findByRole("checkbox", { name: /alpha/ })).toBeInTheDocument();
    expect(
      within(picker).queryByRole("checkbox", { name: /switched-off/ }),
    ).not.toBeInTheDocument();
    expect(within(picker).queryByRole("checkbox", { name: /unscanned/ })).not.toBeInTheDocument();
    expect(within(picker).queryByRole("checkbox", { name: /Mono/ })).not.toBeInTheDocument();
    expect(within(picker).getByRole("checkbox", { name: /Flow diagram/ })).toBeInTheDocument();
    for (const name of ["alpha", "beta", "gamma"]) {
      await user.click(within(picker).getByRole("checkbox", { name: new RegExp(name) }));
    }
    expect(within(picker).getByRole("checkbox", { name: /delta/ })).toBeDisabled();
    expect(within(picker).getByRole("checkbox", { name: /Flow diagram/ })).toBeDisabled();
    expect(within(picker).getByText(/3 of 3 visual skills pinned/)).toBeInTheDocument();
    expect(within(picker).getByText(/share one size budget/)).toBeInTheDocument();
  });

  it("sends pinned skills and lets a pinned style skill replace the style", async () => {
    const user = userEvent.setup();
    skillsApi.listSkills.mockResolvedValue({
      items: [
        userSkill(),
        userSkill({ id: OTHER_SKILL_ID, slug: "sunrise", name: "sunrise", layer: "style" }),
      ],
      system: [],
      nextCursor: null,
    });
    await openForm();
    await user.click(await screen.findByRole("checkbox", { name: /kinetic-explainer/ }));
    await user.click(screen.getByRole("checkbox", { name: /sunrise/ }));
    expect(
      screen.getByText("Your pinned style skill sunrise is used instead of the style above."),
    ).toBeInTheDocument();
    const options = await submitAndRead(user);
    expect(options["pinnedSkillIds"]).toEqual([SKILL_ID, OTHER_SKILL_ID]);
    expect(options["style"]).toBe("sunrise");
  });

  it("maps a pinned_skills_unfit refusal to a message beside the picker", async () => {
    const user = userEvent.setup();
    skillsApi.listSkills.mockResolvedValue({ items: [userSkill()], system: [], nextCursor: null });
    api.createJob.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 422,
        code: "pinned_skills_unfit",
        title: "Pinned skills do not fit",
        detail: null,
        extensions: { reason: "pin_token_budget", skillId: SKILL_ID },
      }),
    );
    await openForm();
    await user.click(await screen.findByRole("checkbox", { name: /kinetic-explainer/ }));
    await user.type(question(), "How does a hash map work?");
    await user.click(screen.getByRole("button", { name: "Create video" }));
    const picker = screen.getByRole("group", { name: "Pinned skills" });
    expect(
      await within(picker).findByText(
        "The pinned skills are too long to be used together. Unpin one.",
      ),
    ).toBeInTheDocument();
    expect(within(picker).getByRole("checkbox", { name: /kinetic-explainer/ })).toBeInvalid();
  });
});

describe("memory indicator", () => {
  it("shows how many memories are active and peeks at them", async () => {
    const user = userEvent.setup();
    memoryApi.listMemories.mockResolvedValue({
      items: [memory({ content: "Prefers short sentences" })],
      nextCursor: null,
    });
    await openForm();
    const section = await screen.findByRole("region", { name: "Memory" });
    expect(within(section).getByText("Using your memories")).toBeInTheDocument();
    expect(within(section).getByText("3 active memories")).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Peek at memories" }));
    const peek = await screen.findByRole("dialog", { name: "Your memories" });
    expect(await within(peek).findByText("Prefers short sentences")).toBeInTheDocument();
    expect(within(peek).getByRole("link", { name: "Manage memories" })).toHaveAttribute(
      "href",
      "/settings/memory",
    );
  });

  it("says memory is off when the switch is off", async () => {
    memoryApi.memorySummary.mockResolvedValue(memorySummary({ memoryEnabled: false }));
    await openForm();
    const section = await screen.findByRole("region", { name: "Memory" });
    expect(within(section).getByText(/Memory is off/)).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "Turn it on" })).toHaveAttribute(
      "href",
      "/settings/memory",
    );
    expect(screen.queryByText("Using your memories")).not.toBeInTheDocument();
  });
});
