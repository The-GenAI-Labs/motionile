import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import manifest from "@/app/manifest";
import { SiteLogo } from "@/components/layouts/site-logo";
import { siteConfig } from "@/config/site";

describe("site logo", () => {
  it("links home with the product name and hides the decorative mark", () => {
    const { container } = render(<SiteLogo />);

    const link = screen.getByRole("link", { name: "Motionile" });
    expect(link).toHaveAttribute("href", "/");
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });
});

describe("site title and description", () => {
  it("keeps the default title free of em dashes and within search result limits", () => {
    expect(siteConfig.title).toBe("Motionile: AI Animated Explainer Video Generator");
    expect(siteConfig.title).not.toMatch(/[–—]/);
    expect(siteConfig.title.length).toBeLessThanOrEqual(60);
    expect(siteConfig.description).not.toMatch(/[–—]/);
    expect(siteConfig.description.length).toBeLessThanOrEqual(160);
  });
});

describe("web app manifest", () => {
  it("names the app and lists the play button icons", () => {
    expect(manifest()).toEqual({
      name: "Motionile: AI Animated Explainer Video Generator",
      short_name: "Motionile",
      description: siteConfig.description,
      id: "/",
      start_url: "/",
      scope: "/",
      display: "standalone",
      background_color: "#0E0E10",
      theme_color: "#0E0E10",
      categories: ["education", "productivity", "multimedia"],
      icons: [
        { src: "/icon", sizes: "512x512", type: "image/png", purpose: "any" },
        { src: "/apple-icon", sizes: "180x180", type: "image/png", purpose: "any" },
      ],
    });
  });
});
