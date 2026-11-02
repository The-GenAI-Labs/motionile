import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SkillTryPanel } from "@/features/skills/components/skill-try-panel";
import { ApiError } from "@/lib/api/api-error";

import { estimateView, job, JOB_ID, RENDER_ID } from "./generation-fixtures";
import { renderWithQuery } from "./render-with-query";
import { skillDetail } from "./skills-fixtures";

const KEY_ONE = "11111111-1111-4111-8111-111111111111";
const KEY_TWO = "22222222-2222-4222-8222-222222222222";

const sse = vi.hoisted(() => ({ fetchEventSource: vi.fn() }));
const generationApi = vi.hoisted(() => ({ estimateJob: vi.fn(), getJob: vi.fn() }));
const skillsApi = vi.hoisted(() => ({ trySkill: vi.fn() }));
const creditsApi = vi.hoisted(() => ({ getWallet: vi.fn() }));

vi.mock("@microsoft/fetch-event-source", () => ({ fetchEventSource: sse.fetchEventSource }));
vi.mock("@/features/generation/api/generation.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...generationApi,
}));
vi.mock("@/features/skills/api/skills.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...skillsApi,
}));
vi.mock("@/features/credits/api/credits.api", () => creditsApi);
vi.mock("@/features/library/components/render-player", () => ({
  RenderPlayer: ({ renderId, title }: { renderId: string; title: string }) => (
    <div role="region" aria-label="Video player">{`${title} ${renderId}`}</div>
  ),
}));

const previewJob = (overrides = {}) =>
  job({
    status: "planning",
    options: { ...job().options, durationSeconds: 10, preview: true, reviewStoryboard: false },
    ...overrides,
  });

beforeEach(() => {
  vi.clearAllMocks();
  sse.fetchEventSource.mockImplementation(() => new Promise<void>(() => undefined));
  generationApi.estimateJob.mockResolvedValue(estimateView());
  generationApi.getJob.mockResolvedValue(previewJob());
  skillsApi.trySkill.mockResolvedValue(previewJob());
  creditsApi.getWallet.mockResolvedValue({
    available: 500,
    balance: 500,
    reserved: 0,
    expiringSoon: [],
  });
  vi.spyOn(globalThis.crypto, "randomUUID")
    .mockReturnValueOnce(KEY_ONE)
    .mockReturnValueOnce(KEY_TWO);
});

const section = () => screen.getByRole("region", { name: "Try it" });

describe("SkillTryPanel", () => {
  it("shows the preview price and starts a preview with one Idempotency-Key", async () => {
    const user = userEvent.setup();
    renderWithQuery(<SkillTryPanel skill={skillDetail()} />);
    expect(await within(section()).findByText(/It costs 15 credits/)).toBeInTheDocument();
    await user.type(
      within(section()).getByRole("textbox", { name: "What should the preview explain?" }),
      "How does a hash map work?",
    );
    await user.click(within(section()).getByRole("button", { name: "Try this skill" }));
    await waitFor(() => {
      expect(skillsApi.trySkill).toHaveBeenCalledWith(skillDetail().id, {
        request: { query: "How does a hash map work?" },
        idempotencyKey: KEY_ONE,
      });
    });
    expect(await within(section()).findByRole("status")).toHaveTextContent("Making the preview");
  });

  it("plays the finished preview inline and offers another try", async () => {
    const user = userEvent.setup();
    generationApi.getJob.mockResolvedValue(
      previewJob({ status: "completed", renderId: RENDER_ID, currentStage: null }),
    );
    skillsApi.trySkill.mockResolvedValue(
      previewJob({ status: "completed", renderId: RENDER_ID, currentStage: null }),
    );
    renderWithQuery(<SkillTryPanel skill={skillDetail()} />);
    await user.type(
      await within(section()).findByRole("textbox", { name: "What should the preview explain?" }),
      "How does a hash map work?",
    );
    await user.click(within(section()).getByRole("button", { name: "Try this skill" }));
    expect(
      await within(section()).findByRole("region", { name: "Video player" }),
    ).toHaveTextContent(RENDER_ID);
    expect(within(section()).getByRole("link", { name: "Open the video page" })).toHaveAttribute(
      "href",
      `/jobs/${JOB_ID}`,
    );
    await user.click(within(section()).getByRole("button", { name: "Try another question" }));
    expect(
      within(section()).getByRole("textbox", { name: "What should the preview explain?" }),
    ).toBeInTheDocument();
  });

  it("explains a failed preview with the returned credits", async () => {
    const user = userEvent.setup();
    const failed = previewJob({
      status: "failed",
      errorCode: "pinned_skill_unavailable",
      errorTitle: null,
      errorMessage: null,
    });
    generationApi.getJob.mockResolvedValue(failed);
    skillsApi.trySkill.mockResolvedValue(failed);
    renderWithQuery(<SkillTryPanel skill={skillDetail()} />);
    await user.type(
      await within(section()).findByRole("textbox", { name: "What should the preview explain?" }),
      "How does a hash map work?",
    );
    await user.click(within(section()).getByRole("button", { name: "Try this skill" }));
    const alert = await within(section()).findByRole("alert");
    expect(alert).toHaveTextContent("A pinned skill was removed, turned off or changed");
    expect(alert).toHaveTextContent("Your credits were returned");
  });

  it("maps a refusal to a message and keeps the form for another attempt", async () => {
    const user = userEvent.setup();
    skillsApi.trySkill.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 422,
        code: "pinned_skills_unfit",
        title: "Pinned skills do not fit",
        detail: null,
        extensions: { reason: "pin_not_ready" },
      }),
    );
    renderWithQuery(<SkillTryPanel skill={skillDetail()} />);
    await user.type(
      await within(section()).findByRole("textbox", { name: "What should the preview explain?" }),
      "How does a hash map work?",
    );
    await user.click(within(section()).getByRole("button", { name: "Try this skill" }));
    expect(await within(section()).findByRole("alert")).toHaveTextContent(
      "has no version that passed the safety scan yet",
    );
    expect(within(section()).getByRole("button", { name: "Try this skill" })).toBeEnabled();
  });

  it("validates the question before sending", async () => {
    const user = userEvent.setup();
    renderWithQuery(<SkillTryPanel skill={skillDetail()} />);
    await user.click(await within(section()).findByRole("button", { name: "Try this skill" }));
    expect(
      await within(section()).findByText("Describe what the preview should explain."),
    ).toBeInTheDocument();
    expect(skillsApi.trySkill).not.toHaveBeenCalled();
  });

  it("sends the visitor to buy credits when the balance cannot cover the preview", async () => {
    generationApi.estimateJob.mockResolvedValue(estimateView({ availableCredits: 5 }));
    renderWithQuery(<SkillTryPanel skill={skillDetail()} />);
    const buy = await within(section()).findByRole("link", {
      name: "Buy credits to try this skill",
    });
    expect(buy).toHaveAttribute("href", "/billing/credits");
    expect(within(section()).queryByRole("button", { name: "Try this skill" })).toBeNull();
  });

  it("is unavailable until a version has passed the scan", () => {
    renderWithQuery(
      <SkillTryPanel skill={skillDetail({ currentVersion: null, latestScanStatus: "pending" })} />,
    );
    expect(
      within(section()).getByText("You can try this skill once a version passes the safety scan."),
    ).toBeInTheDocument();
    expect(within(section()).queryByRole("textbox")).toBeNull();
  });

  it("is unavailable while the skill is turned off", () => {
    renderWithQuery(<SkillTryPanel skill={skillDetail({ enabled: false })} />);
    expect(within(section()).getByText("Turn this skill on to try it.")).toBeInTheDocument();
  });
});
