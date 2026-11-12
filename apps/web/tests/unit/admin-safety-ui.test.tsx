import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AdminSafetyNav } from "@/features/admin-safety/components/admin-safety-nav";
import { ReviewDetailView } from "@/features/admin-safety/components/review-detail";
import { ReviewsQueue } from "@/features/admin-safety/components/reviews-queue";
import { SafetySettingsPanel } from "@/features/admin-safety/components/safety-settings-form";
import {
  categoryRows,
  checkRows,
  SafetyStatisticsPanel,
} from "@/features/admin-safety/components/safety-statistics";
import {
  reviewFiltersFrom,
  settingsFormValues,
  toSettingsUpdate,
} from "@/features/admin-safety/schemas/admin-safety.schema";
import type {
  SafetyReviewDetail,
  SafetyReviewSummary,
  SafetySettings,
  SafetyStatistics,
} from "@/features/admin-safety/types/admin-safety.types";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";

const api = vi.hoisted(() => ({
  listSafetyReviews: vi.fn(),
  getSafetyReview: vi.fn(),
  resolveSafetyReview: vi.fn(),
  getSafetyStatistics: vi.fn(),
  getSafetySettings: vi.fn(),
  updateSafetySettings: vi.fn(),
}));
const session = vi.hoisted(() => ({ permissions: [] as string[] }));
const navigation = vi.hoisted(() => ({ pathname: "/admin/safety" }));

vi.mock("@/features/admin-safety/api/admin-safety.api", () => api);
vi.mock("@/features/auth/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ data: { permissions: session.permissions }, isPending: false }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => navigation.pathname,
  useRouter: () => ({ push: vi.fn() }),
}));

const REVIEW_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de001";
const USER_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de002";
const JOB_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de003";

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

const summary = (overrides: Partial<SafetyReviewSummary> = {}): SafetyReviewSummary => ({
  id: REVIEW_ID,
  check: "moderation",
  decision: "review",
  status: "open",
  isRestricted: false,
  jobId: JOB_ID,
  reasonCode: "moderation_violence",
  topCategory: "violence",
  subjectType: "query",
  subjectId: JOB_ID,
  userId: USER_ID,
  createdAt: "2026-11-05T10:00:00Z",
  resolvedAt: null,
  ...overrides,
});

const detail = (overrides: Partial<SafetyReviewDetail> = {}): SafetyReviewDetail => ({
  ...summary(),
  categoryScores: { violence: 0.612, harassment: 0.04 },
  excerpt: "Show a <b>graphic</b> fight scene",
  legalHoldUntil: null,
  model: "omni-moderation-2024-09-26",
  notes: null,
  provider: "openai",
  requestId: "req_123",
  reviewerId: null,
  user: {
    id: USER_ID,
    flaggedLast90Days: 3,
    history: [
      {
        id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de010",
        check: "injection",
        decision: "block",
        reasonCode: "policy_prompt_injection",
        subjectType: "mcp_input",
        createdAt: "2026-11-01T09:00:00Z",
      },
    ],
  },
  ...overrides,
});

const settings = (overrides: Partial<SafetySettings> = {}): SafetySettings => ({
  failClosed: {
    moderation: true,
    injection: true,
    childSafety: true,
    malware: true,
    likeness: false,
  },
  injectionModel: "pg2-86m-int8",
  injectionThresholdMilli: 900,
  lockedChecks: ["child_safety", "malware"],
  providers: {
    moderation: "openai",
    moderationModel: "omni-moderation-2024-09-26",
    childSafety: "none",
    childSafetyConfigured: false,
  },
  reviewHoldHours: 48,
  thresholds: {
    version: 1,
    defaults: {
      violence: { review: 400, block: 800 },
      sexual: { review: 300, block: 700 },
    },
    subjects: { caption: { violence: { review: 300, block: 600 } } },
  },
  versions: {
    failClosed: 2,
    injectionModel: 1,
    injectionThresholdMilli: 1,
    reviewHoldHours: 3,
    thresholds: 4,
  },
  ...overrides,
});

const statistics = (): SafetyStatistics => ({
  since: "2026-10-30T00:00:00Z",
  until: "2026-11-06T00:00:00Z",
  openReviews: 4,
  unavailable: 2,
  checks: [
    { check: "moderation", decision: "allow", count: 120 },
    { check: "moderation", decision: "review", count: 6 },
    { check: "injection", decision: "block", count: 3 },
  ],
  categories: [
    { category: "violence", decision: "review", count: 5 },
    { category: "violence", decision: "block", count: 2 },
    { category: "harassment", decision: "allow", count: 9 },
  ],
});

beforeEach(() => {
  vi.clearAllMocks();
  session.permissions = ["safety.review"];
  navigation.pathname = "/admin/safety";
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("safety navigation", () => {
  it("shows the settings tab only to safety settings holders", () => {
    const { unmount } = renderWithQuery(<AdminSafetyNav />);
    const nav = screen.getByRole("navigation", { name: "Safety administration" });
    expect(within(nav).getByRole("link", { name: "Review queue" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).queryByRole("link", { name: "Settings" })).not.toBeInTheDocument();
    unmount();

    session.permissions = ["safety.review", "safety.settings"];
    navigation.pathname = "/admin/safety/settings";
    renderWithQuery(<AdminSafetyNav />);
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute("aria-current", "page");
  });
});

describe("review queue", () => {
  it("lists open reviews with their check, reason, decision and restriction", async () => {
    api.listSafetyReviews.mockResolvedValue({
      items: [
        summary(),
        summary({
          id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8de009",
          check: "child_safety",
          decision: "block",
          isRestricted: true,
          subjectType: "avatar",
          topCategory: null,
          reasonCode: null,
        }),
      ],
      nextCursor: null,
    });
    renderWithQuery(<ReviewsQueue />);

    const table = await screen.findByRole("table", { name: "Safety reviews" });
    expect(api.listSafetyReviews).toHaveBeenCalledWith({ status: "open" }, undefined);
    const first = within(within(table).getByRole("row", { name: /Video request/ }));
    expect(first.getByRole("link", { name: "Video request" })).toHaveAttribute(
      "href",
      `/admin/safety/reviews/${REVIEW_ID}`,
    );
    expect(first.getByText("Moderation")).toBeInTheDocument();
    expect(first.getByText("violence")).toBeInTheDocument();
    expect(first.getByText("Open")).toBeInTheDocument();
    const restricted = within(within(table).getByRole("row", { name: /Avatar/ }));
    expect(restricted.getByText("Child safety")).toBeInTheDocument();
    expect(restricted.getByText("Restricted")).toBeInTheDocument();
    expect(restricted.getByText("Blocked")).toBeInTheDocument();
  });

  it("filters by check and subject and clears the filters", async () => {
    const user = userEvent.setup();
    api.listSafetyReviews.mockResolvedValue({ items: [], nextCursor: null });
    renderWithQuery(<ReviewsQueue />);
    expect(
      await screen.findByText("Every review has been resolved.", { exact: false }),
    ).toBeVisible();

    await user.selectOptions(screen.getByRole("combobox", { name: "Check" }), "Prompt injection");
    await user.selectOptions(screen.getByRole("combobox", { name: "Subject" }), "MCP input");
    await waitFor(() => {
      expect(api.listSafetyReviews).toHaveBeenLastCalledWith(
        { status: "open", check: "injection", subjectType: "mcp_input" },
        undefined,
      );
    });

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => {
      expect(api.listSafetyReviews).toHaveBeenLastCalledWith({}, undefined);
    });
  });

  it("ignores filter values the API does not know", () => {
    expect(reviewFiltersFrom("closed", "virus", "query")).toEqual({ subjectType: "query" });
  });

  it("shows the mapped error with a retry", async () => {
    api.listSafetyReviews.mockRejectedValueOnce(problem("forbidden", 403));
    renderWithQuery(<ReviewsQueue />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your account is not allowed to review safety decisions.",
    );
  });
});

describe("review detail", () => {
  it("shows the excerpt as plain text, the scores and the account history", async () => {
    api.getSafetyReview.mockResolvedValue(detail());
    renderWithQuery(<ReviewDetailView reviewId={REVIEW_ID} />);

    const excerpt = await screen.findByText("Show a <b>graphic</b> fight scene");
    expect(excerpt.tagName).toBe("BLOCKQUOTE");
    const scores = screen.getByRole("table", { name: "Category scores" });
    expect(within(scores).getByRole("row", { name: "violence 0.612" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: JOB_ID })).toHaveAttribute(
      "href",
      `/admin/jobs/${JOB_ID}`,
    );
    expect(screen.getByRole("link", { name: USER_ID })).toHaveAttribute(
      "href",
      `/admin/users/${USER_ID}`,
    );
    const history = screen.getByRole("table", { name: "Recent safety decisions for this account" });
    expect(within(history).getByRole("row", { name: /MCP input/ })).toHaveTextContent(
      "policy_prompt_injection",
    );
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  });

  it("never shows content for a restricted review and lets only settings holders resolve it", async () => {
    api.getSafetyReview.mockResolvedValue(
      detail({
        check: "child_safety",
        decision: "block",
        isRestricted: true,
        excerpt: null,
        categoryScores: {},
        requestId: null,
        legalHoldUntil: "2027-05-05T10:00:00Z",
      }),
    );
    const { unmount } = renderWithQuery(<ReviewDetailView reviewId={REVIEW_ID} />);

    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent(
      "The content, its scores and the provider request are never shown",
    );
    expect(screen.queryByRole("heading", { name: "Excerpt" })).not.toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Category scores" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Only holders of the safety settings permission can resolve restricted reviews.",
      ),
    ).toBeVisible();
    unmount();

    session.permissions = ["safety.review", "safety.settings"];
    renderWithQuery(<ReviewDetailView reviewId={REVIEW_ID} />);
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
  });

  it("approves with notes and shows the resolved state", async () => {
    const user = userEvent.setup();
    api.getSafetyReview.mockResolvedValue(detail());
    api.resolveSafetyReview.mockResolvedValue(
      detail({ status: "approved", resolvedAt: "2026-11-05T11:00:00Z", notes: "Educational." }),
    );
    renderWithQuery(<ReviewDetailView reviewId={REVIEW_ID} />);

    await user.click(await screen.findByRole("button", { name: "Approve" }));
    const dialog = screen.getByRole("alertdialog", { name: "Approve this content?" });
    await user.type(
      within(dialog).getByRole("textbox", { name: "Notes (optional)" }),
      "Educational.",
    );
    api.getSafetyReview.mockResolvedValue(
      detail({ status: "approved", resolvedAt: "2026-11-05T11:00:00Z", notes: "Educational." }),
    );
    await user.click(within(dialog).getByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(api.resolveSafetyReview).toHaveBeenCalledWith({
        reviewId: REVIEW_ID,
        outcome: "approve",
        notes: "Educational.",
      });
    });
    expect(await screen.findByText(/This review was approved/)).toBeVisible();
    expect(screen.getByText("Educational.")).toBeVisible();
  });

  it("explains a review that someone else resolved first", async () => {
    const user = userEvent.setup();
    api.getSafetyReview.mockResolvedValue(detail());
    api.resolveSafetyReview.mockRejectedValue(problem("safety_review_already_resolved", 409));
    renderWithQuery(<ReviewDetailView reviewId={REVIEW_ID} />);

    await user.click(await screen.findByRole("button", { name: "Reject" }));
    const dialog = screen.getByRole("alertdialog", { name: "Reject this content?" });
    await user.click(within(dialog).getByRole("button", { name: "Reject" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Someone already resolved this review differently.",
    );
    expect(api.resolveSafetyReview).toHaveBeenCalledWith({
      reviewId: REVIEW_ID,
      outcome: "reject",
      notes: null,
    });
  });
});

describe("statistics", () => {
  it("pivots decisions per check and category", () => {
    const checks = checkRows(statistics());
    expect(checks.find((row) => row.key === "moderation")).toMatchObject({
      allow: 120,
      review: 6,
      block: 0,
    });
    expect(checks.map((row) => row.key)).toEqual([
      "moderation",
      "injection",
      "child_safety",
      "malware",
      "likeness",
    ]);
    expect(categoryRows(statistics()).map((row) => row.key)).toEqual(["violence", "harassment"]);
  });

  it("shows totals and tables and changes the period", async () => {
    const user = userEvent.setup();
    api.getSafetyStatistics.mockResolvedValue(statistics());
    renderWithQuery(<SafetyStatisticsPanel />);

    const totals = await screen.findByRole("region", { name: "Totals" });
    expect(within(totals).getByText("Open reviews").nextSibling).toHaveTextContent("4");
    expect(within(totals).getByText("Checks that were unavailable").nextSibling).toHaveTextContent(
      "2",
    );
    const byCheck = screen.getByRole("table", { name: "Decisions by check" });
    expect(within(byCheck).getByRole("row", { name: /Prompt injection/ })).toHaveTextContent("3");
    expect(screen.getByRole("table", { name: "Decisions by category" })).toBeInTheDocument();
    expect(api.getSafetyStatistics).toHaveBeenCalledWith(7);

    await user.click(screen.getByRole("button", { name: "Last 30 days" }));
    await waitFor(() => {
      expect(api.getSafetyStatistics).toHaveBeenLastCalledWith(30);
    });
    expect(screen.getByRole("button", { name: "Last 30 days" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });
});

describe("safety settings", () => {
  it("sends only the changed settings with the versions it read", () => {
    const current = settings();
    const values = settingsFormValues(current);
    expect(toSettingsUpdate(values, current)).toBeNull();

    const changed = {
      ...values,
      reviewHoldHours: "24",
      failClosed: { ...values.failClosed, likeness: true },
      thresholds: values.thresholds.map((row) =>
        row.subject === "" && row.category === "violence" ? { ...row, block: "750" } : row,
      ),
    };
    expect(toSettingsUpdate(changed, current)).toEqual({
      reviewHoldHours: { value: 24, version: 3 },
      failClosed: { value: { ...current.failClosed, likeness: true }, version: 2 },
      thresholds: {
        value: {
          version: 1,
          defaults: {
            sexual: { review: 300, block: 700 },
            violence: { review: 400, block: 750 },
          },
          subjects: { caption: { violence: { review: 300, block: 600 } } },
        },
        version: 4,
      },
    });
  });

  it("shows the providers, locks production checks and saves a changed threshold", async () => {
    const user = userEvent.setup();
    session.permissions = ["safety.review", "safety.settings"];
    api.getSafetySettings.mockResolvedValue(settings());
    api.updateSafetySettings.mockResolvedValue(
      settings({
        injectionThresholdMilli: 850,
        versions: { ...settings().versions, injectionThresholdMilli: 2 },
      }),
    );
    renderWithQuery(<SafetySettingsPanel />);

    expect(
      await screen.findByText("Not configured. Image uploads are refused in production."),
    ).toBeVisible();
    const childSafety = screen.getByRole("switch", { name: "Child safety" });
    expect(childSafety).toBeChecked();
    expect(childSafety).toBeDisabled();
    expect(childSafety).toHaveAccessibleDescription("Always fails closed in this environment.");
    expect(screen.getByRole("switch", { name: "Likeness" })).toBeEnabled();
    expect(
      screen.getByRole("spinbutton", { name: "Review threshold for violence (Generated caption)" }),
    ).toHaveValue(300);

    const threshold = screen.getByRole("spinbutton", { name: "Block at score (thousandths)" });
    await user.clear(threshold);
    await user.type(threshold, "850");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    await waitFor(() => {
      expect(api.updateSafetySettings).toHaveBeenCalledWith({
        injectionThresholdMilli: { value: 850, version: 1 },
      });
    });
  });

  it("refuses a review threshold above the block threshold and says when nothing changed", async () => {
    const user = userEvent.setup();
    api.getSafetySettings.mockResolvedValue(settings());
    renderWithQuery(<SafetySettingsPanel />);

    await user.click(await screen.findByRole("button", { name: "Save settings" }));
    expect(await screen.findByText("Nothing changed. Edit a value before saving.")).toBeVisible();

    const review = screen.getByRole("spinbutton", {
      name: "Review threshold for sexual (default)",
    });
    await user.clear(review);
    await user.type(review, "900");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    expect(
      await screen.findByText("The review threshold cannot be above the block threshold."),
    ).toBeVisible();
    expect(api.updateSafetySettings).not.toHaveBeenCalled();
  });

  it("adds and removes a subject override", async () => {
    const user = userEvent.setup();
    api.getSafetySettings.mockResolvedValue(settings());
    api.updateSafetySettings.mockResolvedValue(settings());
    renderWithQuery(<SafetySettingsPanel />);

    await user.click(
      await screen.findByRole("button", {
        name: "Remove the violence (Generated caption) override",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Add an override" }));
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Content for the sexual override" }),
      "Memory",
    );
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    await waitFor(() => {
      expect(api.updateSafetySettings).toHaveBeenCalledWith({
        thresholds: {
          value: {
            version: 1,
            defaults: {
              sexual: { review: 300, block: 700 },
              violence: { review: 400, block: 800 },
            },
            subjects: { memory: { sexual: { review: 300, block: 700 } } },
          },
          version: 4,
        },
      });
    });
  });

  it("explains a version conflict and reloads the settings", async () => {
    const user = userEvent.setup();
    api.getSafetySettings.mockResolvedValue(settings());
    api.updateSafetySettings.mockRejectedValue(problem("setting_version_conflict", 409));
    renderWithQuery(<SafetySettingsPanel />);

    const hours = await screen.findByRole("spinbutton", {
      name: "Hours a held video waits for review",
    });
    await user.clear(hours);
    await user.type(hours, "12");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    expect(await screen.findByText(/Someone changed these settings/)).toBeVisible();
    await waitFor(() => {
      expect(api.getSafetySettings).toHaveBeenCalledTimes(2);
    });
  });
});
