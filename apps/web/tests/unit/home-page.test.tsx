import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import HomePage, { metadata } from "@/app/(public)/page";

describe("home page", () => {
  it("leads with the product promise as the main heading", () => {
    render(<HomePage />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Create stunning explainer videos from one question",
      }),
    ).toBeInTheDocument();
  });

  it("shows the value proposition", () => {
    render(<HomePage />);

    expect(
      screen.getByText(/Turn any topic into a narrated, animated explainer video\./),
    ).toBeInTheDocument();
  });

  it("renders the calls to action as accessible links", () => {
    render(<HomePage />);

    for (const action of screen.getAllByRole("link", { name: "Start creating" })) {
      expect(action).toHaveAttribute("href", "/register");
    }
    expect(screen.getByRole("link", { name: "Explore the gallery" })).toHaveAttribute(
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
