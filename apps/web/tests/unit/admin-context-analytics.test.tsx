import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ContextUsagePanel, usageRows } from "@/features/admin-jobs/components/context-usage";
import { FeedbackOverviewPanel } from "@/features/admin-jobs/components/feedback-overview";
import type { ContextUsage, FeedbackOverview } from "@/features/admin-jobs/types/admin-jobs.types";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";

const api = vi.hoisted(() => ({
  listAdminJobs: vi.fn(),
  getAdminJob: vi.fn(),
  getJobAnalytics: vi.fn(),
  getContextAnalytics: vi.fn(),
  getFeedbackAnalytics: vi.fn(),
}));

vi.mock("@/features/admin-jobs/api/admin-jobs.api", () => api);

const withNuqs = (ui: ReactElement, searchParams = "") => (
  <NuqsTestingAdapter searchParams={searchParams}>{ui}</NuqsTestingAdapter>
);

const usage = (overrides: Partial<ContextUsage> = {}): ContextUsage => ({
  completedJobs: 40,
  dateFrom: "2026-10-01",
  dateTo: "2026-10-30",
  jobsWithLibrarySources: 8,
  jobsWithMemories: 20,
  jobsWithUserSkills: 4,
  jobsWithWebSearch: 10,
  librarySourceRate: 0.2,
  librarySourcesUsed: 15,
  memoriesUsed: 61,
  memoryRate: 0.5,
  pinnedSkillUses: 3,
  previewJobs: 6,
  userSkillRate: 0.1,
  webPagesUsed: 25,
  webSearchCalls: 10,
  webSearchCostMicrosUsd: 50_000,
  webSearchRate: 0.25,
  ...overrides,
});

const feedback = (overrides: Partial<FeedbackOverview> = {}): FeedbackOverview => ({
  averageRating: 4.25,
  dateFrom: "2026-10-01",
  dateTo: "2026-10-02",
  days: [
    { day: "2026-10-01", count: 3, averageRating: 4 },
    { day: "2026-10-02", count: 1, averageRating: 5 },
  ],
  distribution: [
    { rating: 1, count: 0 },
    { rating: 2, count: 0 },
    { rating: 3, count: 1 },
    { rating: 4, count: 1 },
    { rating: 5, count: 2 },
  ],
  recentComments: [
    {
      comment: "The pacing was perfect",
      createdAt: "2026-10-02T10:00:00.000Z",
      jobId: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8da001",
      rating: 5,
      tags: ["well_paced", "unknown_tag"],
    },
  ],
  tags: [{ tag: "well_paced", count: 3 }],
  total: 4,
  ...overrides,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("usage statistics", () => {
  it("summarizes memory, knowledge, web search and skill usage", async () => {
    api.getContextAnalytics.mockResolvedValue(usage());
    renderWithQuery(withNuqs(<ContextUsagePanel />));
    const panel = await screen.findByRole("region", {
      name: "Memory, knowledge and web search usage",
    });
    expect(within(panel).getByText("40")).toBeInTheDocument();
    expect(within(panel).getByText("$0.0500")).toBeInTheDocument();
    const table = within(panel).getByRole("table", { name: "Usage by feature" });
    const rowOf = (name: string): HTMLElement => {
      const row = within(table).getByText(name).closest("tr");
      if (row === null) {
        throw new Error(`No row for ${name}`);
      }
      return row;
    };
    const memoryRow = rowOf("Memory");
    expect(memoryRow).toHaveTextContent("50.0%");
    expect(memoryRow).toHaveTextContent("61 memories used");
    expect(rowOf("Web search")).toHaveTextContent("25 pages used");
    expect(rowOf("Your skills")).toHaveTextContent("3 pinned uses");
  });

  it("shows no data when there are no completed jobs", async () => {
    api.getContextAnalytics.mockResolvedValue(
      usage({
        completedJobs: 0,
        memoryRate: null,
        librarySourceRate: null,
        webSearchRate: null,
        userSkillRate: null,
      }),
    );
    renderWithQuery(withNuqs(<ContextUsagePanel />));
    expect(await screen.findAllByText("No data")).toHaveLength(4);
  });

  it("requests the range chosen in the url", async () => {
    api.getContextAnalytics.mockResolvedValue(usage());
    renderWithQuery(withNuqs(<ContextUsagePanel />, "?statsFrom=2026-10-01&statsTo=2026-10-07"));
    await waitFor(() => {
      expect(api.getContextAnalytics).toHaveBeenCalledWith({
        from: "2026-10-01",
        to: "2026-10-07",
      });
    });
  });

  it("reports a failure and retries", async () => {
    const user = userEvent.setup();
    api.getContextAnalytics
      .mockRejectedValueOnce(
        new ApiError({
          kind: "http",
          status: 403,
          code: "forbidden",
          title: "Forbidden",
          detail: null,
        }),
      )
      .mockResolvedValueOnce(usage());
    renderWithQuery(withNuqs(<ContextUsagePanel />));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your account is not allowed to read every user's jobs.",
    );
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Usage by feature" })).toBeInTheDocument();
  });

  it("builds one row per feature", () => {
    expect(usageRows(usage()).map((row) => row.feature)).toEqual([
      "Memory",
      "Knowledge sources",
      "Web search",
      "Your skills",
    ]);
  });
});

describe("feedback overview", () => {
  it("shows the average, distribution, tags, chart and comments without any user", async () => {
    api.getFeedbackAnalytics.mockResolvedValue(feedback());
    renderWithQuery(withNuqs(<FeedbackOverviewPanel />));
    const panel = await screen.findByRole("region", { name: "Video feedback" });
    expect(within(panel).getByText("4.25 of 5")).toBeInTheDocument();
    expect(within(panel).getByRole("img", { name: /Feedback per day/ })).toBeInTheDocument();
    const distribution = within(panel).getByRole("table", { name: "Rating distribution" });
    expect(within(distribution).getByText("5 of 5").closest("tr")).toHaveTextContent("50.0%");
    const tags = within(panel).getByRole("table", { name: "Tags" });
    expect(within(tags).getByText("Well paced")).toBeInTheDocument();
    const comments = within(panel).getByRole("list", { name: "Recent comments" });
    expect(within(comments).getByText("The pacing was perfect")).toBeInTheDocument();
    expect(within(comments).getByText(/Well paced, unknown_tag/)).toBeInTheDocument();
    expect(within(comments).getByRole("link", { name: "View job" })).toHaveAttribute(
      "href",
      "/admin/jobs/0197c5a2-1b2c-7d3e-8f40-5a6b7c8da001",
    );
  });

  it("handles a range without feedback", async () => {
    api.getFeedbackAnalytics.mockResolvedValue(
      feedback({
        averageRating: null,
        total: 0,
        days: [],
        tags: [],
        recentComments: [],
        distribution: [{ rating: 1, count: 0 }],
      }),
    );
    renderWithQuery(withNuqs(<FeedbackOverviewPanel />));
    expect(await screen.findAllByText("No data")).toHaveLength(2);
    expect(screen.getByText("No comments in this range.")).toBeInTheDocument();
    expect(screen.getByText("No tags in this range.")).toBeInTheDocument();
  });
});
