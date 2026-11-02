import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as adminContext from "@/app/(super-admin)/admin/analytics/context/page";
import * as adminFeedback from "@/app/(super-admin)/admin/analytics/feedback/page";
import { adminNavigation } from "@/config/navigation";

const { requirePermissions } = vi.hoisted(() => ({
  requirePermissions: vi.fn(() => Promise.resolve()),
}));

vi.mock("@/lib/auth/require-permissions", () => ({ requirePermissions }));
vi.mock("@/features/admin-jobs/components/context-usage", () => ({
  ContextUsagePanel: () => <div role="region" aria-label="Usage panel" />,
}));
vi.mock("@/features/admin-jobs/components/feedback-overview", () => ({
  FeedbackOverviewPanel: () => <div role="region" aria-label="Feedback panel" />,
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("phase 10 admin pages", () => {
  it.each([
    ["/admin/analytics/context", adminContext.metadata],
    ["/admin/analytics/feedback", adminFeedback.metadata],
  ])("%s is private and has a canonical url", (path, metadata) => {
    expect(metadata.robots).toEqual({ index: false, follow: false });
    expect(metadata.alternates?.canonical).toBe(`https://motionile.test${path}`);
    expect(metadata.description).toBeTruthy();
  });

  it("gives each page its own description", () => {
    expect(adminContext.metadata.description).not.toBe(adminFeedback.metadata.description);
  });

  it("guards the usage statistics with jobs.read_all", async () => {
    render(await adminContext.default());
    expect(requirePermissions).toHaveBeenLastCalledWith(["jobs.read_all"]);
    expect(screen.getByRole("heading", { level: 1, name: "Usage statistics" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Usage panel" })).toBeInTheDocument();
  });

  it("guards the feedback overview with jobs.read_all", async () => {
    render(await adminFeedback.default());
    expect(requirePermissions).toHaveBeenLastCalledWith(["jobs.read_all"]);
    expect(screen.getByRole("heading", { level: 1, name: "Video feedback" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Feedback panel" })).toBeInTheDocument();
  });

  it("lists both pages in the admin navigation behind jobs.read_all", () => {
    const items = adminNavigation.items as readonly {
      title: string;
      href: string;
      permission: string;
    }[];
    expect(items.find((item) => item.href === "/admin/analytics/context")).toMatchObject({
      title: "Usage statistics",
      permission: "jobs.read_all",
    });
    expect(items.find((item) => item.href === "/admin/analytics/feedback")).toMatchObject({
      title: "Video feedback",
      permission: "jobs.read_all",
    });
  });
});
