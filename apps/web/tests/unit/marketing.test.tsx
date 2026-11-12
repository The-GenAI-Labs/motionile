import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ExplorePage, * as explore from "@/app/(public)/explore/page";
import { PricingContent } from "@/features/billing/components/pricing-content";
import { HoverVideo } from "@/features/marketing/components/hover-video";

import { products } from "./billing-fixtures";

const { catalogTree } = vi.hoisted(() => ({ catalogTree: vi.fn() }));

vi.mock("@/features/catalog/api/catalog.server.api", () => ({ catalogTree }));

type ObserverCallback = (entries: { intersectionRatio: number }[]) => void;

const observers: ObserverCallback[] = [];

class TestIntersectionObserver {
  constructor(callback: ObserverCallback) {
    observers.push(callback);
  }
  observe(): void {
    return undefined;
  }
  disconnect(): void {
    return undefined;
  }
}

const mediaQueries = (matching: readonly string[]) =>
  vi.fn((query: string) => ({ matches: matching.includes(query) }));

let play: ReturnType<typeof vi.fn<() => Promise<void>>>;
let pause: ReturnType<typeof vi.fn<() => void>>;

beforeEach(() => {
  observers.length = 0;
  play = vi.fn<() => Promise<void>>(() => Promise.resolve());
  pause = vi.fn<() => void>();
  vi.stubGlobal("IntersectionObserver", TestIntersectionObserver);
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(play);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(pause);
  window.matchMedia = mediaQueries([]) as unknown as typeof window.matchMedia;
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const scrollIntoView = (ratio: number) => {
  for (const callback of observers) {
    callback([{ intersectionRatio: ratio }]);
  }
};

describe("hover video", () => {
  it("plays only while hovered or focused on devices with a pointer", () => {
    render(
      <HoverVideo src="/videos/gallery/fractals.mp4" poster="/images/gallery/fractals.webp">
        <a href="/create">Make one</a>
      </HoverVideo>,
    );
    const frame = screen.getByRole("link", { name: "Make one" }).parentElement;
    if (frame === null) throw new Error("missing frame");

    scrollIntoView(1);
    expect(play).not.toHaveBeenCalled();

    fireEvent.pointerEnter(frame);
    expect(play).toHaveBeenCalledTimes(1);
    fireEvent.pointerLeave(frame);
    expect(pause).toHaveBeenCalled();

    fireEvent.focusIn(screen.getByRole("link", { name: "Make one" }));
    expect(play).toHaveBeenCalledTimes(2);
  });

  it("plays while mostly visible on touch screens and stops when scrolled away", () => {
    window.matchMedia = mediaQueries(["(hover: none)"]) as unknown as typeof window.matchMedia;
    render(
      <HoverVideo src="/videos/gallery/fractals.mp4" poster="/images/gallery/fractals.webp" />,
    );

    scrollIntoView(0.3);
    expect(play).not.toHaveBeenCalled();
    scrollIntoView(0.8);
    expect(play).toHaveBeenCalledTimes(1);
    pause.mockClear();
    scrollIntoView(0);
    expect(pause).toHaveBeenCalled();
  });

  it("never autoplays when the visitor prefers reduced motion", () => {
    window.matchMedia = mediaQueries([
      "(hover: none)",
      "(prefers-reduced-motion: reduce)",
    ]) as unknown as typeof window.matchMedia;
    render(
      <HoverVideo
        src="/videos/gallery/fractals.mp4"
        poster="/images/gallery/fractals.webp"
        playInView
      />,
    );

    scrollIntoView(1);
    expect(play).not.toHaveBeenCalled();
  });
});

describe("explore page", () => {
  it("has a unique description and a canonical url", () => {
    expect(explore.metadata.alternates?.canonical).toBe("https://motionile.test/explore");
    expect(explore.metadata.description).toMatch(/gallery/);
  });

  it("shows the gallery and links each catalog category", async () => {
    catalogTree.mockResolvedValue({
      categories: [
        {
          id: "c1",
          slug: "education",
          name: "Education",
          description: "Learning made clear.",
          children: [{}, {}],
        },
      ],
    });

    render(await ExplorePage());

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Explore the gallery and see ideas come alive",
      }),
    ).toBeInTheDocument();
    const featured = screen.getByRole("list", { name: "Featured explainers" });
    expect(within(featured).getAllByRole("article")).toHaveLength(5);
    expect(
      within(screen.getByRole("list", { name: "More explainers" })).getAllByRole("article"),
    ).toHaveLength(4);
    const categories = screen.getByRole("list", { name: "Categories" });
    expect(within(categories).getByRole("link", { name: /Education/ })).toHaveAttribute(
      "href",
      "/explore/education",
    );
    expect(screen.getByRole("searchbox", { name: "Search topics" })).toBeInTheDocument();
  });

  it("falls back to the subjects it covers when the catalog cannot be reached", async () => {
    catalogTree.mockRejectedValue(new TypeError("fetch failed"));

    render(await ExplorePage());

    const categories = screen.getByRole("list", { name: "Categories" });
    expect(within(categories).getByRole("heading", { name: "Education" })).toBeInTheDocument();
    expect(within(categories).queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });
});

describe("pricing comparison", () => {
  it("compares every plan's credits and features for the chosen period", () => {
    render(<PricingContent products={products} />);

    const table = screen.getByRole("table", { name: "Compare plans, billed every month" });
    expect(within(table).getByRole("columnheader", { name: /Pro/ })).toHaveTextContent("₹499");
    expect(
      within(table).getByRole("rowheader", { name: "Priority rendering" }),
    ).toBeInTheDocument();
    expect(within(table).getAllByRole("img", { name: "Included" }).length).toBeGreaterThan(0);
    expect(screen.getByRole("article", { name: "Team" })).toBeInTheDocument();
  });
});
