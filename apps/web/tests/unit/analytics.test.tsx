import { render } from "@testing-library/react";
import type { ScriptProps } from "next/script";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildAnalyticsScript } from "@/lib/analytics/analytics-script";

const scriptProps = vi.hoisted(() => ({ calls: [] as ScriptProps[] }));

vi.mock("next/script", () => ({
  default: (props: ScriptProps) => {
    scriptProps.calls.push(props);
    return null;
  },
}));

const WEBSITE_ID = "4f8b2c1e-6d3a-4b7f-9e2d-1a5c8f3b7d90";
const SCRIPT = "https://stats.motionile.com/script.js";

afterEach(() => {
  scriptProps.calls.length = 0;
  vi.unstubAllEnvs();
  vi.resetModules();
});

const renderAnalytics = async () => {
  const { Analytics } = await import("@/components/layouts/analytics");
  return render(<Analytics />);
};

describe("analytics script", () => {
  it("is built only when both the script and the website id are set", () => {
    const site = { NEXT_PUBLIC_SITE_URL: "https://motionile.com" };

    expect(
      buildAnalyticsScript({
        ...site,
        NEXT_PUBLIC_ANALYTICS_SRC: undefined,
        NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: undefined,
      }),
    ).toBeUndefined();
    expect(
      buildAnalyticsScript({
        ...site,
        NEXT_PUBLIC_ANALYTICS_SRC: SCRIPT,
        NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: undefined,
      }),
    ).toBeUndefined();
    expect(
      buildAnalyticsScript({
        ...site,
        NEXT_PUBLIC_ANALYTICS_SRC: undefined,
        NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: WEBSITE_ID,
      }),
    ).toBeUndefined();
  });

  it("limits tracking to the site host and drops the query string and hash", () => {
    expect(
      buildAnalyticsScript({
        NEXT_PUBLIC_SITE_URL: "https://motionile.com",
        NEXT_PUBLIC_ANALYTICS_SRC: SCRIPT,
        NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: WEBSITE_ID,
      }),
    ).toEqual({
      src: SCRIPT,
      "data-website-id": WEBSITE_ID,
      "data-domains": "motionile.com",
      "data-exclude-search": "true",
      "data-exclude-hash": "true",
    });
  });

  it("renders nothing when analytics is not configured", async () => {
    const { container } = await renderAnalytics();

    expect(container).toBeEmptyDOMElement();
    expect(scriptProps.calls).toEqual([]);
  });

  it("loads the tracker after the page is interactive when configured", async () => {
    vi.stubEnv("NEXT_PUBLIC_ANALYTICS_SRC", SCRIPT);
    vi.stubEnv("NEXT_PUBLIC_ANALYTICS_WEBSITE_ID", WEBSITE_ID);

    await renderAnalytics();

    expect(scriptProps.calls).toEqual([
      {
        strategy: "afterInteractive",
        src: SCRIPT,
        "data-website-id": WEBSITE_ID,
        "data-domains": "motionile.test",
        "data-exclude-search": "true",
        "data-exclude-hash": "true",
      },
    ]);
  });

  it("is part of the public layout", async () => {
    vi.stubEnv("NEXT_PUBLIC_ANALYTICS_SRC", SCRIPT);
    vi.stubEnv("NEXT_PUBLIC_ANALYTICS_WEBSITE_ID", WEBSITE_ID);
    vi.doMock("next/navigation", () => ({ usePathname: () => "/" }));
    const { default: PublicLayout } = await import("@/app/(public)/layout");

    render(
      <PublicLayout>
        <p>content</p>
      </PublicLayout>,
    );

    expect(scriptProps.calls.map((props) => props.src)).toEqual([SCRIPT]);
  });
});
