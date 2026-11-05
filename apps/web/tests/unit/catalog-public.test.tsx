import "@/features/catalog/components/explore-search-results";

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SubcategoryPage from "@/app/(public)/explore/[category]/[subcategory]/page";
import { ExploreSearch } from "@/features/catalog/components/explore-search";
import { TopicList } from "@/features/catalog/components/topic-list";
import type { CatalogTopic } from "@/features/catalog/types/catalog.types";

const catalogApi = vi.hoisted(() => ({ searchCatalog: vi.fn(), loadSubcategoryPage: vi.fn() }));
const catalogServerApi = vi.hoisted(() => ({
  CatalogFetchError: class extends Error {},
  catalogRedirect: vi.fn(),
  catalogStaticPaths: vi.fn(),
  catalogSubcategory: vi.fn(),
}));

vi.mock("@/features/catalog/api/catalog.api", () => catalogApi);
vi.mock("@/features/catalog/api/catalog.server.api", () => catalogServerApi);

const timestamp = "2026-11-01T00:00:00.000Z";

const topic = (index: number, title: string): CatalogTopic => ({
  categoryId: "01900000-0000-7000-8000-000000000002",
  createdAt: timestamp,
  difficulty: "beginner",
  id: `01900000-0000-7000-8000-00000000010${String(index)}`,
  isActive: true,
  seoDescription: null,
  seoTitle: null,
  skillHints: [],
  slug: title.toLowerCase().replaceAll(" ", "-"),
  sortOrder: index,
  suggestedDurationMs: 60_000,
  summary: `${title} explained.`,
  title,
  updatedAt: timestamp,
  version: 1,
});

const node = (name: string, level: "category" | "subcategory") => ({
  createdAt: timestamp,
  description: `${name} description.`,
  icon: null,
  id: level === "category" ? "01900000-0000-7000-8000-000000000001" : topic(0, name).categoryId,
  isActive: true,
  level,
  name,
  parentId: null,
  seoDescription: null,
  seoTitle: null,
  slug: name.toLowerCase(),
  sortOrder: 0,
  updatedAt: timestamp,
  version: 1,
});

const linearEquations = topic(1, "Linear Equations");
const derivatives = topic(2, "Derivatives");

beforeEach(() => {
  vi.clearAllMocks();
});

describe("explore search", () => {
  it("loads the results only once a query is long enough", async () => {
    const user = userEvent.setup();
    catalogApi.searchCatalog.mockResolvedValue({
      items: [{ ...linearEquations, path: "/explore/education/mathematics/linear-equations" }],
      nextCursor: null,
    });
    render(<ExploreSearch />);

    const search = screen.getByRole("searchbox", { name: "Search topics" });
    await user.type(search, "l");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(catalogApi.searchCatalog).not.toHaveBeenCalled();

    await user.type(search, "i");
    const result = await screen.findByRole("link", { name: "Linear Equations" });
    expect(result).toHaveAttribute("href", "/explore/education/mathematics/linear-equations");
    expect(catalogApi.searchCatalog).toHaveBeenCalledWith("li");

    await user.clear(search);
    expect(screen.queryByRole("link", { name: "Linear Equations" })).not.toBeInTheDocument();
  });

  it("says when nothing matched", async () => {
    const user = userEvent.setup();
    catalogApi.searchCatalog.mockResolvedValueOnce({ items: [], nextCursor: null });
    render(<ExploreSearch />);

    await user.type(screen.getByRole("searchbox", { name: "Search topics" }), "zz");
    expect(await screen.findByText("No topics matched “zz”.")).toBeInTheDocument();
  });
});

describe("topic list", () => {
  it("loads further pages on request and skips topics already shown", async () => {
    const user = userEvent.setup();
    catalogApi.loadSubcategoryPage.mockResolvedValue({
      topics: { items: [linearEquations, derivatives], nextCursor: null },
    });
    render(
      <TopicList
        category="education"
        subcategory="mathematics"
        initialTopics={[linearEquations]}
        initialCursor="next-page"
      />,
    );

    expect(catalogApi.loadSubcategoryPage).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Linear Equations" })).toHaveAttribute(
      "href",
      "/explore/education/mathematics/linear-equations",
    );

    await user.click(screen.getByRole("button", { name: "Load more" }));

    expect(await screen.findByRole("link", { name: "Derivatives" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Linear Equations" })).toHaveLength(1);
    expect(catalogApi.loadSubcategoryPage).toHaveBeenCalledWith(
      "education",
      "mathematics",
      "next-page",
    );
    expect(screen.getByText("All topics are shown.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });
});

describe("subcategory page", () => {
  it("nests the topic headings under a topics section", async () => {
    catalogServerApi.catalogSubcategory.mockResolvedValue({
      category: node("Education", "category"),
      subcategory: node("Mathematics", "subcategory"),
      topics: { items: [linearEquations, derivatives], nextCursor: null },
    });
    render(
      await SubcategoryPage({
        params: Promise.resolve({ category: "education", subcategory: "mathematics" }),
      }),
    );

    const levels = screen
      .getAllByRole("heading")
      .map((heading) => Number(heading.tagName.replace("H", "")));
    expect(levels).toEqual([1, 2, 3, 3]);
    expect(screen.getByRole("heading", { level: 1, name: "Mathematics" })).toBeInTheDocument();
    const topics = screen.getByRole("region", { name: "Topics" });
    expect(
      within(topics)
        .getAllByRole("heading", { level: 3 })
        .map((h) => h.textContent),
    ).toEqual(["Linear Equations", "Derivatives"]);
  });
});
