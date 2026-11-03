import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as adminMonitor from "@/app/(super-admin)/admin/publishing/page";
import * as adminPublication from "@/app/(super-admin)/admin/publishing/publications/[publicationId]/page";
import * as adminSpecs from "@/app/(super-admin)/admin/publishing/specs/page";
import * as adminStatistics from "@/app/(super-admin)/admin/publishing/statistics/page";
import * as publicationPage from "@/app/(user)/publications/[publicationId]/page";
import * as publicationsPage from "@/app/(user)/publications/page";
import { adminNavigation, userAreaPaths, userNavigation } from "@/config/navigation";

import { PUBLICATION_ID } from "./publication-fixtures";

const { requirePermissions, notFound } = vi.hoisted(() => ({
  requirePermissions: vi.fn(() => Promise.resolve()),
  notFound: vi.fn(() => {
    throw new Error("not-found");
  }),
}));

vi.mock("@/lib/auth/require-permissions", () => ({ requirePermissions }));
vi.mock("next/navigation", () => ({ notFound }));
vi.mock("@/features/admin-publishing/components/monitor-table", () => ({
  MonitorTable: () => <div role="region" aria-label="Monitor panel" />,
}));
vi.mock("@/features/admin-publishing/components/monitor-detail", () => ({
  MonitorDetail: ({ publicationId }: { publicationId: string }) => (
    <div role="region" aria-label={`Inspection of ${publicationId}`} />
  ),
}));
vi.mock("@/features/admin-publishing/components/specs-manager", () => ({
  SpecsManager: () => <div role="region" aria-label="Specifications panel" />,
}));
vi.mock("@/features/admin-publishing/components/statistics-panel", () => ({
  StatisticsPanel: () => <div role="region" aria-label="Statistics panel" />,
}));
vi.mock("@/features/publishing/components/publications/publications-list", () => ({
  PublicationsList: () => <div role="region" aria-label="History panel" />,
}));
vi.mock("@/features/publishing/components/publications/publication-detail", () => ({
  PublicationDetail: ({ publicationId }: { publicationId: string }) => (
    <div role="region" aria-label={`Progress of ${publicationId}`} />
  ),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("publishing admin pages", () => {
  it.each([
    ["/admin/publishing", adminMonitor.metadata],
    ["/admin/publishing/statistics", adminStatistics.metadata],
    ["/admin/publishing/specs", adminSpecs.metadata],
  ])("%s is private and has a canonical url", (path, metadata) => {
    expect(metadata.robots).toEqual({ index: false, follow: false });
    expect(metadata.alternates?.canonical).toBe(`https://motionile.test${path}`);
    expect(metadata.description).toBeTruthy();
  });

  it("gives each page its own description", () => {
    const descriptions = [
      adminMonitor.metadata.description,
      adminStatistics.metadata.description,
      adminSpecs.metadata.description,
      adminPublication.metadata.description,
    ];
    expect(new Set(descriptions).size).toBe(descriptions.length);
  });

  it("guards the monitor with publishing.read_all", async () => {
    render(await adminMonitor.default());
    expect(requirePermissions).toHaveBeenLastCalledWith(["publishing.read_all"]);
    expect(screen.getByRole("heading", { level: 1, name: "Publishing monitor" })).toBeVisible();
    expect(screen.getByRole("region", { name: "Monitor panel" })).toBeInTheDocument();
  });

  it("guards the inspection with publishing.read_all", async () => {
    render(
      await adminPublication.default({
        params: Promise.resolve({ publicationId: PUBLICATION_ID }),
      }),
    );
    expect(requirePermissions).toHaveBeenLastCalledWith(["publishing.read_all"]);
    expect(
      screen.getByRole("region", { name: `Inspection of ${PUBLICATION_ID}` }),
    ).toBeInTheDocument();
  });

  it("guards the statistics with publishing.read_all", async () => {
    render(await adminStatistics.default());
    expect(requirePermissions).toHaveBeenLastCalledWith(["publishing.read_all"]);
    expect(screen.getByRole("region", { name: "Statistics panel" })).toBeInTheDocument();
  });

  it("guards the specifications with publishing.specs.manage", async () => {
    render(await adminSpecs.default());
    expect(requirePermissions).toHaveBeenLastCalledWith(["publishing.specs.manage"]);
    expect(
      screen.getByRole("heading", { level: 1, name: "Platform specifications" }),
    ).toBeVisible();
    expect(screen.getByRole("region", { name: "Specifications panel" })).toBeInTheDocument();
  });

  it("lists publishing in the admin navigation behind publishing.read_all", () => {
    const items = adminNavigation.items as readonly {
      title: string;
      href: string;
      permission: string;
    }[];
    expect(items.find((item) => item.href === "/admin/publishing")).toMatchObject({
      title: "Publishing",
      permission: "publishing.read_all",
    });
  });
});

describe("publication pages", () => {
  it("are private with their own descriptions and canonical urls", async () => {
    const detail = await publicationPage.generateMetadata({
      params: Promise.resolve({ publicationId: PUBLICATION_ID }),
    });

    expect(publicationsPage.metadata.robots).toEqual({ index: false, follow: false });
    expect(publicationsPage.metadata.alternates?.canonical).toBe(
      "https://motionile.test/publications",
    );
    expect(detail.alternates?.canonical).toBe(
      `https://motionile.test/publications/${PUBLICATION_ID}`,
    );
    expect(detail.description).not.toBe(publicationsPage.metadata.description);
  });

  it("renders the history with a link to the library", () => {
    render(<publicationsPage.default />);

    expect(screen.getByRole("heading", { level: 1, name: "Publications" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Your library" })).toHaveAttribute("href", "/library");
    expect(screen.getByRole("region", { name: "History panel" })).toBeInTheDocument();
  });

  it("renders the progress of a publication", async () => {
    render(
      await publicationPage.default({ params: Promise.resolve({ publicationId: PUBLICATION_ID }) }),
    );

    expect(
      screen.getByRole("region", { name: `Progress of ${PUBLICATION_ID}` }),
    ).toBeInTheDocument();
  });

  it("answers not found for an identifier that is not valid", async () => {
    await expect(
      publicationPage.default({ params: Promise.resolve({ publicationId: "nope" }) }),
    ).rejects.toThrow("not-found");
    expect(notFound).toHaveBeenCalled();
  });

  it("keeps the history in the user navigation and the user area", () => {
    expect(userNavigation.items.map((item) => item.href)).toContain("/publications");
    expect(userAreaPaths).toContain("/publications");
  });
});
