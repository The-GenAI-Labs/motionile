import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import AuthLayout from "@/app/(auth)/layout";

vi.mock("@/app/providers", () => ({
  Providers: ({ children }: { children: React.ReactNode }) => children,
}));

describe("auth layout", () => {
  it("puts the form in the main landmark beside a decorative showcase", () => {
    const { container } = render(
      <AuthLayout>
        <h1>Welcome back</h1>
      </AuthLayout>,
    );

    const main = screen.getByRole("main");
    expect(
      within(main).getByRole("heading", { level: 1, name: "Welcome back" }),
    ).toBeInTheDocument();
    expect(within(main).getByRole("link", { name: "Motionile" })).toHaveAttribute("href", "/");
    expect(within(main).getByRole("link", { name: "Terms" })).toHaveAttribute(
      "href",
      "/legal/terms",
    );

    const showcase = container.querySelector("aside > [aria-hidden='true']");
    expect(showcase).not.toBeNull();
    const videos = showcase?.querySelectorAll("video") ?? [];
    expect(videos).toHaveLength(5);
    for (const video of videos) {
      expect(video).toHaveAttribute("preload", "none");
    }
    expect(showcase).toHaveTextContent("Explain how two waves interfere, in 45 seconds");
  });
});
