import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import HomePage, { metadata } from "@/app/(public)/page";

describe("home page", () => {
  it("leads with the product promise as the main heading", () => {
    render(<HomePage />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "The video editor you just talk to",
      }),
    ).toBeInTheDocument();
  });

  it("keeps the hero to the heading, the highlights and the editor", () => {
    render(<HomePage />);

    const hero = screen.getByRole("region", { name: "The video editor you just talk to" });
    expect(within(hero).getByRole("list", { name: "Every video is" })).toBeInTheDocument();
    expect(within(hero).getByRole("figure")).toBeInTheDocument();
    expect(within(hero).queryByRole("link", { name: "Start creating" })).not.toBeInTheDocument();
  });

  it("puts the Claude and ChatGPT link under the heading", () => {
    render(<HomePage />);

    const heading = screen.getByRole("heading", { level: 1 });
    const link = screen.getByRole("link", { name: /Works inside Claude and ChatGPT/ });
    expect(link).toHaveAttribute("href", "/integrations/mcp");
    expect(heading.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("circles the heading with example edits that screen readers skip", () => {
    render(<HomePage />);

    const hero = screen.getByRole("region", { name: "The video editor you just talk to" });
    const orbit = within(hero)
      .getAllByRole("list", { hidden: true })
      .find((list) => list.closest("[aria-hidden='true']") !== null);
    expect(orbit).toBeDefined();
    expect(within(orbit ?? hero).getAllByRole("listitem", { hidden: true })).toHaveLength(12);
  });

  it("renders the calls to action as accessible links", () => {
    render(<HomePage />);

    for (const action of screen.getAllByRole("link", { name: "Start creating" })) {
      expect(action).toHaveAttribute("href", "/register");
    }
    expect(screen.getByRole("link", { name: "Explore the full gallery" })).toHaveAttribute(
      "href",
      "/explore",
    );
    expect(screen.getByRole("link", { name: "See pricing" })).toHaveAttribute("href", "/pricing");
  });

  it("lists every publishing channel for screen readers", () => {
    render(<HomePage />);

    const channels = screen.getByRole("region", {
      name: "Publish to every channel your audience uses",
    });
    const names = within(within(channels).getByRole("list"))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(names).toContain("YouTube");
    expect(names).toContain("LinkedIn");
  });

  it("plays gallery previews from local sample files and links each to a new video", () => {
    render(<HomePage />);

    const preview = screen.getByRole("article", { name: "How waves interfere" });
    const video = preview.querySelector("video");
    expect(video).toHaveAttribute("preload", "none");
    expect(video?.querySelector("source")).toHaveAttribute(
      "src",
      "/videos/gallery/wave-interference.mp4",
    );
    expect(
      within(preview).getByRole("link", {
        name: "Make a video about How two waves add up and cancel out",
      }),
    ).toHaveAttribute("href", "/create?topic=How%20two%20waves%20add%20up%20and%20cancel%20out");
  });

  it("describes every video with the hero highlights", () => {
    render(<HomePage />);

    const highlights = within(screen.getByRole("list", { name: "Every video is" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(highlights).toEqual([
      "Narrated",
      "Animated",
      "16:9, 9:16 and 1:1",
      "Publish everywhere",
    ]);
  });

  it("links every chapter of the scrubber to a section of the page", () => {
    const { container } = render(<HomePage />);

    const chapters = within(screen.getByRole("navigation", { name: "Chapters" })).getAllByRole(
      "link",
    );
    expect(chapters.map((chapter) => chapter.textContent)).toEqual([
      "Intro",
      "Edit by asking",
      "Features",
      "How it works",
      "Gallery",
      "Who it is for",
      "Topics",
      "Start",
    ]);
    for (const chapter of chapters) {
      const target = chapter.getAttribute("href") ?? "";
      expect(container.querySelector(target)).toBeInstanceOf(HTMLElement);
    }
  });

  it("presents the six features in a grid", () => {
    render(<HomePage />);

    const features = within(screen.getByRole("list", { name: "Features" }))
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent);
    expect(features).toEqual([
      "Narration comes first",
      "A storyboard you approve",
      "Your brand on every frame",
      "Every aspect ratio",
      "Publish everywhere",
      "Inside Claude and ChatGPT",
    ]);
  });

  it("shows edits that start as one sentence", () => {
    render(<HomePage />);

    const edits = within(screen.getByRole("list", { name: "Example edits" })).getAllByRole(
      "listitem",
    );
    expect(edits.map((edit) => edit.firstElementChild?.textContent)).toEqual([
      "Shorten the intro to five seconds",
      "Switch everything to my brand colours",
      "Cut a vertical version for Shorts",
    ]);
  });

  it("describes the editor mock-up for screen readers", () => {
    render(<HomePage />);

    expect(screen.getByRole("figure")).toHaveTextContent(
      "The Motionile editor: a chat on the left where you ask for changes",
    );
  });

  it("names the people it is made for", () => {
    render(<HomePage />);

    const audiences = within(screen.getByRole("list", { name: "Audiences" }))
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent);
    expect(audiences).toEqual([
      "Educators",
      "Developers and DevRel",
      "Marketers",
      "Founders and teams",
    ]);
  });

  it("lists the four steps in order", () => {
    render(<HomePage />);

    const steps = within(screen.getByRole("list", { name: "Steps" }))
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent);
    expect(steps).toEqual(["Topic", "Storyboard", "Narration", "Video"]);
  });

  it("showcases categories with sample topics", () => {
    render(<HomePage />);

    const categories = screen.getByRole("list", { name: "Categories" });
    expect(within(categories).getByRole("heading", { name: "Education" })).toBeInTheDocument();
    expect(within(categories).getByRole("heading", { name: "System Design" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Cybersecurity sample topics" })).toBeInTheDocument();
  });

  it("emits Organization, WebSite and SoftwareApplication JSON-LD", () => {
    const { container } = render(<HomePage />);
    const script = container.querySelector('script[type="application/ld+json"]');
    const data = JSON.parse(script?.textContent ?? "[]") as { "@type": string }[];

    expect(data.map((item) => item["@type"])).toEqual([
      "Organization",
      "WebSite",
      "SoftwareApplication",
    ]);
  });

  it("uses the absolute default title and the home canonical url", () => {
    expect(metadata.title).toEqual({
      absolute: "Motionile: AI Animated Explainer Video Generator",
    });
    expect(metadata.alternates?.canonical).toBe("https://motionile.test/");
  });
});
