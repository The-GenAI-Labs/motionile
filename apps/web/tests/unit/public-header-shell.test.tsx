import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PublicHeaderShell } from "@/components/layouts/public-header-shell";

afterEach(() => {
  vi.unstubAllGlobals();
  window.scrollY = 0;
});

describe("public header shell", () => {
  it("sits in the hero at the top and turns into the glass bar once the page scrolls", () => {
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      callback(0);
      return 0;
    });
    render(
      <PublicHeaderShell>
        <span>Motionile</span>
      </PublicHeaderShell>,
    );

    const header = screen.getByRole("banner");
    expect(header).toHaveAttribute("data-scrolled", "false");

    act(() => {
      window.scrollY = 300;
      fireEvent.scroll(window);
    });
    expect(header).toHaveAttribute("data-scrolled", "true");

    act(() => {
      window.scrollY = 0;
      fireEvent.scroll(window);
    });
    expect(header).toHaveAttribute("data-scrolled", "false");
  });
});
