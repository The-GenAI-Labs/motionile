import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { adminPublishingNavigation } from "@/config/navigation";
import { AdminPublishingNav } from "@/features/admin-publishing/components/admin-publishing-nav";
import { MonitorDetail } from "@/features/admin-publishing/components/monitor-detail";
import { MonitorTable } from "@/features/admin-publishing/components/monitor-table";
import { SpecsManager } from "@/features/admin-publishing/components/specs-manager";
import { StatisticsPanel } from "@/features/admin-publishing/components/statistics-panel";
import { ApiError } from "@/lib/api/api-error";

import {
  monitored,
  monitoredDetail,
  monitoredTarget,
  OTHER_PUBLICATION_ID,
  PUBLICATION_ID,
  spec,
  USER_ID,
  YOUTUBE_TARGET_ID,
} from "./publication-fixtures";
import { renderWithQuery } from "./render-with-query";
import { nth } from "./test-helpers";

const api = vi.hoisted(() => ({
  listMonitoredPublications: vi.fn(),
  getMonitoredPublication: vi.fn(),
  reprocessTarget: vi.fn(),
  listPlatformSpecs: vi.fn(),
  updatePlatformSpec: vi.fn(),
  getPublishingStatistics: vi.fn(),
}));
const session = vi.hoisted(() => ({ permissions: [] as string[] }));

vi.mock("@/features/admin-publishing/api/admin-publishing.api", () => api);
vi.mock("@/features/auth/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ data: { permissions: session.permissions }, isPending: false }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/admin/publishing",
  useRouter: () => ({ push: vi.fn() }),
}));

const withNuqs = (ui: ReactElement, searchParams = "") => (
  <NuqsTestingAdapter searchParams={searchParams} hasMemory>
    {ui}
  </NuqsTestingAdapter>
);

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

beforeEach(() => {
  vi.clearAllMocks();
  session.permissions = [];
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("publishing administration navigation", () => {
  it("shows the monitor and the statistics to people who may read every publication", () => {
    session.permissions = ["publishing.read_all"];
    render(<AdminPublishingNav />);

    const nav = screen.getByRole("navigation", { name: "Publishing administration" });
    expect(within(nav).getByRole("link", { name: "Monitor" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: "Statistics" })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Specifications" })).not.toBeInTheDocument();
  });

  it("shows the specifications only to people who may manage them", () => {
    session.permissions = ["publishing.specs.manage"];
    render(<AdminPublishingNav />);

    const nav = screen.getByRole("navigation", { name: "Publishing administration" });
    expect(within(nav).getByRole("link", { name: "Specifications" })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Monitor" })).not.toBeInTheDocument();
  });

  it("shows nothing without a publishing permission, and everything with both", () => {
    const { unmount } = render(<AdminPublishingNav />);
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    unmount();

    session.permissions = ["publishing.read_all", "publishing.specs.manage"];
    render(<AdminPublishingNav />);
    expect(screen.getAllByRole("link")).toHaveLength(adminPublishingNavigation.length);
  });
});

describe("publications monitor", () => {
  beforeEach(() => {
    api.listMonitoredPublications.mockResolvedValue({ items: [monitored()], nextCursor: null });
  });

  it("lists every user's publications with their outcome and a link to the detail", async () => {
    renderWithQuery(withNuqs(<MonitorTable />));

    const table = await screen.findByRole("region", { name: "Publications" });
    const row = within(nth(within(table).getAllByRole("row"), 1));
    expect(row.getByText("Partly published")).toBeInTheDocument();
    expect(row.getByText("YouTube, DEV Community")).toBeInTheDocument();
    expect(row.getByText("1 of 2 published")).toBeInTheDocument();
    expect(row.getByText("1 failed")).toBeInTheDocument();
    expect(row.getByText("0 / 12")).toBeInTheDocument();
    expect(row.getByRole("link", { name: /Inspect the publication from/ })).toHaveAttribute(
      "href",
      `/admin/publishing/publications/${PUBLICATION_ID}`,
    );
    expect(row.getByRole("link", { name: USER_ID.slice(0, 8) })).toHaveAttribute(
      "href",
      `/admin/users/${USER_ID}`,
    );
  });

  it("filters the failed and the unknown ones", async () => {
    renderWithQuery(withNuqs(<MonitorTable />));
    await screen.findByRole("region", { name: "Publications" });

    await userEvent.selectOptions(screen.getByLabelText("Problem"), "unknown");

    await waitFor(() => {
      expect(api.listMonitoredPublications).toHaveBeenLastCalledWith(
        { problem: "unknown" },
        undefined,
      );
    });
  });

  it("filters by platform, status and user", async () => {
    renderWithQuery(withNuqs(<MonitorTable />));
    await screen.findByRole("region", { name: "Publications" });

    await userEvent.selectOptions(screen.getByLabelText("Platform"), "tiktok");
    await userEvent.selectOptions(screen.getByLabelText("Status"), "failed");
    await userEvent.type(screen.getByLabelText("User ID"), USER_ID);

    await waitFor(() => {
      expect(api.listMonitoredPublications).toHaveBeenLastCalledWith(
        { platform: "tiktok", status: "failed", userId: USER_ID },
        undefined,
      );
    });
  });

  it("reads the filters from the address and clears them", async () => {
    renderWithQuery(withNuqs(<MonitorTable />, "problem=failed&platform=youtube"));

    await waitFor(() => {
      expect(api.listMonitoredPublications).toHaveBeenCalledWith(
        { platform: "youtube", problem: "failed" },
        undefined,
      );
    });
    expect(screen.getByLabelText("Problem")).toHaveValue("failed");

    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(screen.getByLabelText("Problem")).toHaveValue("");
  });

  it("loads the next page", async () => {
    api.listMonitoredPublications
      .mockResolvedValueOnce({ items: [monitored()], nextCursor: "c2" })
      .mockResolvedValueOnce({
        items: [monitored({ id: OTHER_PUBLICATION_ID, platforms: ["tiktok"] })],
        nextCursor: null,
      });
    renderWithQuery(withNuqs(<MonitorTable />));

    await userEvent.click(await screen.findByRole("button", { name: "Load more" }));

    await waitFor(() => {
      expect(
        within(screen.getByRole("region", { name: "Publications" })).getByText("TikTok"),
      ).toBeInTheDocument();
    });
    expect(api.listMonitoredPublications).toHaveBeenLastCalledWith({}, "c2");
  });

  it("explains a refusal and offers a retry", async () => {
    api.listMonitoredPublications.mockRejectedValueOnce(problem("forbidden", 403));
    renderWithQuery(withNuqs(<MonitorTable />));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("not allowed");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("region", { name: "Publications" })).toBeInTheDocument();
  });
});

describe("publication inspection", () => {
  it("shows the state, attempts and classified error of each target, never credentials", async () => {
    api.getMonitoredPublication.mockResolvedValue(monitoredDetail());
    renderWithQuery(<MonitorDetail publicationId={PUBLICATION_ID} />);

    const youtube = within(await screen.findByRole("article", { name: "YouTube" }));
    expect(youtube.getByText("Failed")).toBeInTheDocument();
    expect(youtube.getByText("3")).toBeInTheDocument();
    expect(youtube.getByText("uploading")).toBeInTheDocument();
    const error = within(youtube.getByRole("region", { name: "Error of the YouTube post" }));
    expect(error.getByText(/Class: Declined by the platform \(rejected\)/)).toBeInTheDocument();
    expect(error.getByText("video_rejected")).toBeInTheDocument();
    expect(error.getByText("The video was rejected by the platform.")).toBeInTheDocument();
    expect(screen.queryByText(/token|secret|password|api key/i)).not.toBeInTheDocument();
    expect(youtube.queryByRole("button", { name: /Reprocess/ })).not.toBeInTheDocument();
  });

  it("re-checks an unknown target after a confirmation", async () => {
    api.getMonitoredPublication.mockResolvedValue(
      monitoredDetail({
        targets: [
          monitoredTarget({
            status: "unknown",
            errorClass: "transient",
            reconcileAttempts: 2,
            unknownSince: "2026-11-03T10:04:00.000Z",
          }),
        ],
      }),
    );
    api.reprocessTarget.mockResolvedValue(monitoredTarget({ status: "unknown" }));
    renderWithQuery(<MonitorDetail publicationId={PUBLICATION_ID} />);

    await userEvent.click(await screen.findByRole("button", { name: "Reprocess YouTube" }));
    const dialog = await screen.findByRole("alertdialog", {
      name: "Re-check the YouTube outcome?",
    });
    expect(api.reprocessTarget).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Re-check" }));

    await waitFor(() => {
      expect(api.reprocessTarget).toHaveBeenCalledWith(YOUTUBE_TARGET_ID);
    });
    expect(api.getMonitoredPublication.mock.calls.length).toBeGreaterThan(1);
  });

  it("runs a stuck target of a running publication again, and explains a refusal", async () => {
    api.getMonitoredPublication.mockResolvedValue(
      monitoredDetail({
        status: "publishing",
        targets: [monitoredTarget({ status: "uploading", errorClass: null, lastError: null })],
      }),
    );
    api.reprocessTarget.mockRejectedValue(problem("target_not_reprocessable", 409));
    renderWithQuery(<MonitorDetail publicationId={PUBLICATION_ID} />);

    await userEvent.click(await screen.findByRole("button", { name: "Reprocess YouTube" }));
    const dialog = await screen.findByRole("alertdialog", {
      name: "Run the YouTube post again?",
    });
    await userEvent.click(within(dialog).getByRole("button", { name: "Run again" }));

    expect(await within(dialog).findByText(/cannot be reprocessed now/)).toBeVisible();
  });

  it("offers a retry when the publication cannot be loaded", async () => {
    api.getMonitoredPublication.mockRejectedValueOnce(problem("publication_not_found", 404));
    renderWithQuery(<MonitorDetail publicationId={PUBLICATION_ID} />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("no longer exists");

    api.getMonitoredPublication.mockResolvedValue(monitoredDetail());
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("article", { name: "YouTube" })).toBeInTheDocument();
  });
});

describe("platform specifications", () => {
  beforeEach(() => {
    api.listPlatformSpecs.mockResolvedValue({
      items: [spec(), spec({ platform: "devto", isEnabled: false, apiVersion: null, version: 1 })],
    });
  });

  it("lists the limits with their verification dates and sources", async () => {
    renderWithQuery(<SpecsManager />);

    const table = await screen.findByRole("region", { name: "Platform specifications" });
    const rows = within(table).getAllByRole("row");
    const youtube = within(nth(rows, 1));
    expect(youtube.getByText("Enabled")).toBeInTheDocument();
    expect(youtube.getByText("6 per hour")).toBeInTheDocument();
    expect(youtube.getByText(/Caption 5,000/)).toBeInTheDocument();
    expect(youtube.getByText(/2 Nov 2026/)).toBeInTheDocument();
    expect(youtube.getByText("1 official sources")).toBeInTheDocument();
    expect(within(nth(rows, 2)).getByText("Disabled")).toBeInTheDocument();
  });

  const openEditor = async () => {
    renderWithQuery(<SpecsManager />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit YouTube" }));
    return screen.findByRole("dialog", { name: "Edit the YouTube specification" });
  };

  it("saves only the changed values together with the version it read", async () => {
    api.updatePlatformSpec.mockResolvedValue(spec({ captionMaxChars: 4000, version: 4 }));
    const dialog = await openEditor();

    const caption = within(dialog).getByLabelText("Caption limit (characters)");
    await userEvent.clear(caption);
    await userEvent.type(caption, "4000");
    await userEvent.click(within(dialog).getByRole("switch", { name: "Enabled" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(api.updatePlatformSpec).toHaveBeenCalledWith({
        platform: "youtube",
        update: { version: 3, captionMaxChars: 4000, isEnabled: false },
      });
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("lets the admin record the verification date and shows the official sources", async () => {
    api.updatePlatformSpec.mockResolvedValue(spec({ version: 4 }));
    const dialog = await openEditor();
    expect(
      within(dialog).getByRole("link", {
        name: "https://developers.google.com/youtube/v3/docs/videos/insert",
      }),
    ).toHaveAttribute("rel", expect.stringContaining("noopener"));

    const verified = within(dialog).getByLabelText("Verified on");
    await userEvent.clear(verified);
    await userEvent.type(verified, "2026-11-03");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(api.updatePlatformSpec).toHaveBeenCalledWith({
        platform: "youtube",
        update: {
          version: 3,
          metadata: {
            sourceUrls: ["https://developers.google.com/youtube/v3/docs/videos/insert"],
            verifiedOn: "2026-11-03",
          },
        },
      });
    });
  });

  it("clears optional limits only when the admin asks for it and sends null", async () => {
    api.updatePlatformSpec.mockResolvedValue(spec({ version: 4, titleMaxChars: null }));
    const dialog = await openEditor();

    expect(within(dialog).getByLabelText("Title limit (characters)")).toHaveValue("100");
    await userEvent.click(
      within(dialog).getByRole("checkbox", { name: "Remove Title limit (characters)" }),
    );
    expect(within(dialog).getByLabelText("Title limit (characters)")).toBeDisabled();
    expect(within(dialog).getByLabelText("Title limit (characters)")).toHaveValue("");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Remove API version" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(api.updatePlatformSpec).toHaveBeenCalledWith({
        platform: "youtube",
        update: { version: 3, titleMaxChars: null, apiVersion: null },
      });
    });
  });

  it("restores the value when the removal is undone and offers no removal for required limits", async () => {
    const dialog = await openEditor();
    const remove = within(dialog).getByRole("checkbox", { name: "Remove Hashtag limit" });

    await userEvent.click(remove);
    await userEvent.click(remove);

    expect(within(dialog).getByLabelText("Hashtag limit")).toBeEnabled();
    expect(within(dialog).getByLabelText("Hashtag limit")).toHaveValue("15");
    expect(
      within(dialog).queryByRole("checkbox", { name: "Remove Posts per account per day" }),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole("checkbox", { name: /Remove Caption limit/ }),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole("checkbox", { name: /Remove Posts per hour/ }),
    ).not.toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(
      await within(dialog).findByText("Change at least one value before saving."),
    ).toBeVisible();
  });

  it("does not clear a limit the platform never had", async () => {
    api.listPlatformSpecs.mockResolvedValue({ items: [spec({ rateLimitPerDay: null })] });
    const dialog = await openEditor();

    expect(
      within(dialog).queryByRole("checkbox", { name: "Remove Posts per day" }),
    ).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText("Posts per day")).toHaveValue("");
  });

  it("refuses values that are not valid before calling the server", async () => {
    const dialog = await openEditor();

    const hourly = within(dialog).getByLabelText("Posts per hour");
    await userEvent.clear(hourly);
    await userEvent.type(hourly, "many");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await within(dialog).findByText(/Posts per hour must be a whole number/)).toBeVisible();
    expect(api.updatePlatformSpec).not.toHaveBeenCalled();
  });

  it("says when nothing changed", async () => {
    const dialog = await openEditor();

    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(
      await within(dialog).findByText("Change at least one value before saving."),
    ).toBeVisible();
    expect(api.updatePlatformSpec).not.toHaveBeenCalled();
  });

  it("reloads the list and tells the admin when someone else saved first", async () => {
    api.updatePlatformSpec.mockRejectedValue(problem("platform_spec_version_conflict", 409));
    const dialog = await openEditor();
    const caption = within(dialog).getByLabelText("Caption limit (characters)");
    await userEvent.clear(caption);
    await userEvent.type(caption, "4000");

    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText(/Someone else changed this specification/)).toBeVisible();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(api.listPlatformSpecs.mock.calls.length).toBeGreaterThan(1);
  });

  it("explains other refusals inside the dialog", async () => {
    api.updatePlatformSpec.mockRejectedValue(problem("platform_spec_invalid", 422));
    const dialog = await openEditor();
    const caption = within(dialog).getByLabelText("Caption limit (characters)");
    await userEvent.clear(caption);
    await userEvent.type(caption, "4000");

    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await within(dialog).findByText(/not valid together/)).toBeVisible();
  });
});

describe("publishing statistics", () => {
  const statistics = {
    days: 30,
    since: "2026-10-04T00:00:00.000Z",
    totalTargets: 12,
    totalCreditsCharged: 96,
    platforms: [
      {
        platform: "youtube",
        total: 8,
        published: 6,
        failed: 1,
        unknown: 1,
        cancelled: 0,
        successRate: 0.75,
        averageSecondsToPublish: 125,
        creditsCharged: 72,
      },
      {
        platform: "x",
        total: 4,
        published: 4,
        failed: 0,
        unknown: 0,
        cancelled: 0,
        successRate: 1,
        averageSecondsToPublish: 12,
        creditsCharged: 24,
      },
      {
        platform: "ghost",
        total: 0,
        published: 0,
        failed: 0,
        unknown: 0,
        cancelled: 0,
        successRate: null,
        averageSecondsToPublish: null,
        creditsCharged: 0,
      },
    ],
  };

  beforeEach(() => {
    api.getPublishingStatistics.mockResolvedValue(statistics);
  });

  it("shows the success rate, average time and credits per platform with a chart", async () => {
    renderWithQuery(withNuqs(<StatisticsPanel />));

    const table = await screen.findByRole("region", {
      name: "Publishing statistics per platform",
    });
    const rows = within(table).getAllByRole("row");
    const youtube = within(nth(rows, 1));
    expect(youtube.getByText("75.0%")).toBeInTheDocument();
    expect(youtube.getByText("2 min 5 s")).toBeInTheDocument();
    expect(youtube.getByText("72")).toBeInTheDocument();
    expect(within(nth(rows, 3)).getAllByText("No data")).toHaveLength(2);
    const totals = within(screen.getByRole("region", { name: "Totals" }));
    expect(totals.getByText("12")).toBeInTheDocument();
    expect(totals.getByText("96")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Posts per platform/ })).toBeInTheDocument();
    expect(api.getPublishingStatistics).toHaveBeenCalledWith(30);
  });

  it("changes the period", async () => {
    renderWithQuery(withNuqs(<StatisticsPanel />));
    await screen.findByRole("region", { name: "Totals" });
    expect(screen.getByRole("button", { name: "Last 30 days" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await userEvent.click(screen.getByRole("button", { name: "Last 90 days" }));

    await waitFor(() => {
      expect(api.getPublishingStatistics).toHaveBeenLastCalledWith(90);
    });
    expect(screen.getByRole("button", { name: "Last 90 days" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("ignores a period it does not offer", async () => {
    renderWithQuery(withNuqs(<StatisticsPanel />, "days=1000"));

    await waitFor(() => {
      expect(api.getPublishingStatistics).toHaveBeenCalledWith(30);
    });
  });

  it("offers a retry when the statistics cannot be loaded", async () => {
    api.getPublishingStatistics.mockRejectedValueOnce(problem("rate_limited", 429));
    renderWithQuery(withNuqs(<StatisticsPanel />));

    const alert = await screen.findByRole("alert");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("region", { name: "Totals" })).toBeInTheDocument();
  });
});
