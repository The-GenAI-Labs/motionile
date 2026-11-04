import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SidebarNav } from "@/components/layouts/sidebar-nav";
import { adminNavigation, resolveNavigationItem } from "@/config/navigation";

const session = vi.hoisted(() => ({ permissions: [] as string[], pathname: "/admin" }));

vi.mock("@/features/auth/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ data: { permissions: session.permissions } }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => session.pathname }));

const publishing = adminNavigation.items.find((item) => item.title === "Publishing");

beforeEach(() => {
  session.permissions = [];
  session.pathname = "/admin";
});

describe("resolving an administration entry", () => {
  it("keeps the entry for its own permission and sends the others to their page", () => {
    if (publishing === undefined) {
      throw new Error("The Publishing entry is missing");
    }

    expect(resolveNavigationItem(publishing, ["publishing.read_all"])?.href).toBe(
      "/admin/publishing",
    );
    expect(
      resolveNavigationItem(publishing, ["publishing.read_all", "publishing.specs.manage"])?.href,
    ).toBe("/admin/publishing");
    expect(resolveNavigationItem(publishing, ["publishing.specs.manage"])?.href).toBe(
      "/admin/publishing/specs",
    );
    expect(resolveNavigationItem(publishing, ["users.read"])).toBeNull();
  });
});

describe("administration sidebar", () => {
  it("shows Publishing to a user who may only manage the specifications", () => {
    session.permissions = ["publishing.specs.manage"];
    session.pathname = "/admin/publishing/specs";
    render(<SidebarNav area="admin" />);

    const nav = screen.getByRole("navigation", { name: "Admin" });
    const link = within(nav).getByRole("link", { name: "Publishing" });
    expect(link).toHaveAttribute("href", "/admin/publishing/specs");
    expect(link).toHaveAttribute("aria-current", "page");
  });

  it("links Publishing to the monitor for anyone who may read every publication", () => {
    session.permissions = ["publishing.read_all", "publishing.specs.manage"];
    render(<SidebarNav area="admin" />);

    expect(screen.getByRole("link", { name: "Publishing" })).toHaveAttribute(
      "href",
      "/admin/publishing",
    );
  });

  it("hides Publishing without either permission", () => {
    session.permissions = ["users.read"];
    render(<SidebarNav area="admin" />);

    expect(screen.queryByRole("link", { name: "Publishing" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Users" })).toBeInTheDocument();
  });
});
