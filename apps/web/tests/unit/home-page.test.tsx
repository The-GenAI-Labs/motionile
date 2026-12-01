import { fireEvent, render, screen, within } from "@testing-library/react";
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
      "Ask",
      "Storyboard",
      "Features",
      "Formats",
      "Who it is for",
      "Gallery",
      "Start",
    ]);
    for (const chapter of chapters) {
      const target = chapter.getAttribute("href") ?? "";
      expect(container.querySelector(target)).toBeInstanceOf(HTMLElement);
    }
  });

  it("presents the eight features as clips", () => {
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
      "Images and stock inside scenes",
      "Made with AI, and labelled",
    ]);
  });

  it("plans a storyboard from the request the visitor types", () => {
    render(<HomePage />);

    fireEvent.change(screen.getByRole("textbox", { name: "Ask for a video" }), {
      target: { value: "How rainbows form, as a 20 second vertical Short" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Plan the storyboard" }));

    expect(screen.getByText("How rainbows form")).toBeInTheDocument();
    const details = within(screen.getByRole("list", { name: "Plan details" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(details).toEqual(["9:16", "0:20", "4 scenes"]);
    const scenes = within(screen.getByRole("list", { name: "Planned scenes" })).getAllByRole(
      "listitem",
    );
    expect(scenes).toHaveLength(4);
    expect(scenes.at(-1)).toHaveTextContent("0:20");
  });

  it("drops a scene from the cut when its narration is struck out", () => {
    render(<HomePage />);

    const narration = screen.getByRole("list", { name: "Narration by scene" });
    const hook = within(narration).getByRole("button", { name: /Every sound you hear/ });
    expect(screen.getByText(/every scene in the cut/)).toHaveTextContent("Runtime 0:24");

    fireEvent.click(hook);

    expect(hook).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/1 of 4 scenes dropped/)).toHaveTextContent("Runtime 0:18");
    fireEvent.click(screen.getByRole("button", { name: "Restore all scenes" }));
    expect(hook).toHaveAttribute("aria-pressed", "false");
  });

  it("switches the preview between the three aspect ratios", () => {
    render(<HomePage />);

    const group = screen.getByRole("group", { name: "Aspect ratio" });
    const vertical = within(group).getByRole("button", { name: "9:16" });
    fireEvent.click(vertical);

    expect(vertical).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: "16:9" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByText(/9:16 for Shorts, Reels and TikTok/)).toBeInTheDocument();
  });

  it("lists the eleven video types", () => {
    render(<HomePage />);

    expect(
      within(screen.getByRole("list", { name: "Video types" })).getAllByRole("listitem"),
    ).toHaveLength(11);
  });

  it("answers common questions", () => {
    render(<HomePage />);

    const faq = screen.getByRole("region", { name: "Questions, answered" });
    expect(within(faq).getByText("How is it priced?")).toBeInTheDocument();
    expect(within(faq).getByText("Can I use it from Claude or ChatGPT?")).toBeInTheDocument();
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
