import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as mcpPage from "@/app/(public)/integrations/mcp/page";
import * as privacyPage from "@/app/(public)/legal/privacy/page";
import * as termsPage from "@/app/(public)/legal/terms/page";
import {
  adminNavigation,
  crawlerDisallowedPaths,
  footerNavigation,
  publicPages,
  settingsNavigation,
} from "@/config/navigation";
import { AdminAuthorization } from "@/features/admin/components/admin-authorization";
import { ReportDetailView } from "@/features/admin-moderation/components/report-detail";
import { ConsentGate } from "@/features/consents/components/consent-gate";
import { generationErrorMessage } from "@/features/generation/errors";
import { FirstRunTip } from "@/features/onboarding/components/first-run-tip";
import { WelcomeCreditsBanner } from "@/features/onboarding/components/welcome-credits-banner";
import { guideStageForStatus } from "@/features/onboarding/schemas/onboarding.schema";
import { AccountNotices } from "@/features/users/components/account-notices";
import { ApiError } from "@/lib/api/api-error";

import { REPORT_ID, reportDetail, USER_ID } from "./phase12-fixtures";
import { renderWithQuery } from "./render-with-query";

const authApi = vi.hoisted(() => ({ currentUser: vi.fn(), logout: vi.fn() }));
const consentsApi = vi.hoisted(() => ({ readConsents: vi.fn(), acceptConsents: vi.fn() }));
const usersApi = vi.hoisted(() => ({ userProfile: vi.fn() }));
const creditsApi = vi.hoisted(() => ({ listLedger: vi.fn() }));
const onboardingApi = vi.hoisted(() => ({ readOnboarding: vi.fn(), updateOnboarding: vi.fn() }));
const moderationApi = vi.hoisted(() => ({
  getReport: vi.fn(),
  listReports: vi.fn(),
  actOnReport: vi.fn(),
  liftLimits: vi.fn(),
  unblockShareLink: vi.fn(),
}));

vi.mock("@/features/auth/api/auth.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...authApi,
}));
vi.mock("@/features/consents/api/consents.api", () => consentsApi);
vi.mock("@/features/users/api/users.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...usersApi,
}));
vi.mock("@/features/credits/api/credits.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...creditsApi,
}));
vi.mock("@/features/admin-moderation/api/admin-moderation.api", () => moderationApi);
vi.mock("@/features/onboarding/api/onboarding.api", () => onboardingApi);

const freshOnboarding = { tourStarted: false, tourDismissed: false, welcomeDismissedFor: null };

const sessionUser = (overrides: Record<string, unknown> = {}) => ({
  id: USER_ID,
  name: "Asha",
  roles: ["user"],
  permissions: [],
  status: "active",
  contacts: [],
  hasPassword: true,
  linkedProviders: [],
  consentRequired: false,
  ...overrides,
});

const profile = (overrides: Record<string, unknown> = {}) => ({
  id: USER_ID,
  name: "Asha",
  avatarUrl: null,
  locale: "en-IN",
  status: "active",
  createdAt: "2026-11-01T00:00:00Z",
  consentRequired: false,
  notices: [],
  contacts: [
    {
      id: "0199aabb-1111-7111-8111-000000000001",
      kind: "email",
      value: "asha@example.com",
      primary: true,
      verified: true,
      deliverable: true,
    },
  ],
  ...overrides,
});

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  onboardingApi.readOnboarding.mockResolvedValue(freshOnboarding);
  onboardingApi.updateOnboarding.mockImplementation((update: Record<string, unknown>) =>
    Promise.resolve({ ...freshOnboarding, ...update }),
  );
});

describe("public MCP integration page", () => {
  it("renders one heading, the server address and the connection steps", () => {
    render(<mcpPage.default />);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByText("https://mcp.motionile.test/mcp")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Steps for ChatGPT" })).toHaveTextContent(
      "Add custom MCP server",
    );
    expect(
      screen.getByRole("list", { name: "Steps for Claude Free, Pro, Max and Ultra" }),
    ).toHaveTextContent("Add custom connector");
    expect(
      screen.getByRole("table", { name: "Motionile permissions for assistants" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/listed in the (Claude|Anthropic) directory/i),
    ).not.toBeInTheDocument();
  });

  it("publishes FAQPage structured data that matches the visible FAQ", () => {
    const { container } = render(<mcpPage.default />);
    const script = container.querySelector('script[type="application/ld+json"]');
    const data = JSON.parse(script?.textContent ?? "{}") as {
      "@type": string;
      mainEntity: { name: string }[];
    };
    expect(data["@type"]).toBe("FAQPage");
    for (const question of data.mainEntity) {
      expect(screen.getByText(question.name)).toBeInTheDocument();
    }
  });

  it("has canonical, indexable metadata and is linked from the footer and sitemap", () => {
    expect(mcpPage.metadata.alternates?.canonical).toBe("https://motionile.test/integrations/mcp");
    expect(mcpPage.metadata.openGraph?.url).toBe("https://motionile.test/integrations/mcp");
    expect(publicPages.map((page) => page.path)).toContain("/integrations/mcp");
    expect(footerNavigation.flatMap((group) => group.links.map((link) => link.href))).toContain(
      "/integrations/mcp",
    );
  });
});

describe("legal pages", () => {
  it("explains DPDP rights, cookies and assistants in the privacy policy", () => {
    render(<privacyPage.default />);
    expect(screen.getByRole("note", { name: "Draft notice" })).toHaveTextContent(
      "Draft: pending legal review.",
    );
    for (const right of [
      "Access:",
      "Correction:",
      "Erasure:",
      "Nomination:",
      "Grievance redressal:",
    ]) {
      expect(screen.getByText(right)).toBeInTheDocument();
    }
    expect(screen.getByText(/so we do not show a cookie banner/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /AI assistants and API keys/ })).toBeInTheDocument();
    expect(screen.getAllByText(/\[Grievance Officer name\]/).length).toBeGreaterThan(0);
  });

  it("covers MCP connections and API keys in the terms", () => {
    render(<termsPage.default />);
    expect(
      screen.getByRole("heading", { name: /AI assistants, MCP connections and API keys/ }),
    ).toBeInTheDocument();
    expect(screen.getByText(/An API key is shown once/)).toBeInTheDocument();
  });
});

describe("navigation and authorization", () => {
  it("adds the integrations settings tab and the new admin areas", () => {
    expect(settingsNavigation.map((item) => item.href)).toContain("/settings/integrations");
    const items = adminNavigation.items as readonly { href: string; permission?: string }[];
    expect(items.find((item) => item.href === "/admin/moderation")?.permission).toBe(
      "moderation.manage",
    );
    expect(items.find((item) => item.href === "/admin/support")?.permission).toBe("support.read");
    expect(items.find((item) => item.href === "/admin/integrations")?.permission).toBe(
      "integrations.manage",
    );
    expect(crawlerDisallowedPaths).toEqual(expect.arrayContaining(["/confirm", "/oauth"]));
  });

  it.each(["moderation.manage", "support.read", "integrations.manage"])(
    "lets a holder of only %s into the console",
    async (permission) => {
      authApi.currentUser.mockResolvedValue(sessionUser({ permissions: [permission] }));
      renderWithQuery(
        <AdminAuthorization>
          <p>Console</p>
        </AdminAuthorization>,
      );
      expect(await screen.findByText("Console")).toBeInTheDocument();
    },
  );
});

describe("account notices", () => {
  it("asks the user to update an email that bounced", async () => {
    usersApi.userProfile.mockResolvedValue(
      profile({
        notices: ["email_suppressed"],
        contacts: [{ ...profile().contacts[0], deliverable: false }],
      }),
    );
    renderWithQuery(<AccountNotices />);
    const notice = await screen.findByRole("alert", { name: "We cannot email you" });
    expect(notice).toHaveTextContent("Emails to this address bounced or were marked as spam");
    expect(notice).toHaveTextContent("asha@example.com");
    expect(within(notice).getByRole("link", { name: "Update contacts" })).toHaveAttribute(
      "href",
      "/settings/profile",
    );
  });

  it("shows nothing when every address is deliverable", async () => {
    usersApi.userProfile.mockResolvedValue(profile());
    renderWithQuery(<AccountNotices />);
    await waitFor(() => {
      expect(usersApi.userProfile).toHaveBeenCalled();
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("consent re-acceptance", () => {
  const status = {
    required: true,
    termsVersion: "2026-12-01",
    privacyVersion: "2026-12-01",
    accepted: [],
  };

  it("blocks the app until the current versions are accepted", async () => {
    const user = userEvent.setup();
    authApi.currentUser.mockResolvedValue(sessionUser({ consentRequired: true }));
    consentsApi.readConsents.mockResolvedValue(status);
    consentsApi.acceptConsents.mockResolvedValue({ ...status, required: false });
    renderWithQuery(<ConsentGate />);
    const dialog = await screen.findByRole("alertdialog", { name: "We updated our terms" });
    expect(
      within(dialog).getByRole("link", { name: /Terms of Service \(version 2026-12-01\)/ }),
    ).toHaveAttribute("href", "/legal/terms");
    await user.click(within(dialog).getByRole("button", { name: "Accept and continue" }));
    expect(
      await within(dialog).findByText("Tick the box to accept the updated documents."),
    ).toBeInTheDocument();
    expect(consentsApi.acceptConsents).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("checkbox"));
    await user.click(within(dialog).getByRole("button", { name: "Accept and continue" }));
    await waitFor(() => {
      expect(consentsApi.acceptConsents).toHaveBeenCalledWith({
        termsVersion: "2026-12-01",
        privacyVersion: "2026-12-01",
      });
    });
  });

  it("stays hidden when consent is current", async () => {
    authApi.currentUser.mockResolvedValue(sessionUser());
    renderWithQuery(<ConsentGate />);
    await waitFor(() => {
      expect(authApi.currentUser).toHaveBeenCalled();
    });
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(consentsApi.readConsents).not.toHaveBeenCalled();
  });
});

describe("launch experience", () => {
  it("shows the welcome credits once and remembers the dismissal", async () => {
    const user = userEvent.setup();
    creditsApi.listLedger.mockResolvedValue({
      items: [
        {
          id: "0199aabb-1111-7111-8111-00000000000a",
          createdAt: new Date().toISOString(),
          delta: 50,
          reason: "promo_grant",
          refId: null,
          refType: "promo",
          balanceAfter: 50,
          reservedAfter: 0,
          reservedDelta: 0,
        },
      ],
      nextCursor: null,
    });
    renderWithQuery(<WelcomeCreditsBanner />);
    const banner = await screen.findByRole("status", { name: "Welcome credits" });
    expect(banner).toHaveTextContent("50 welcome credits");
    await user.click(within(banner).getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("status", { name: "Welcome credits" })).not.toBeInTheDocument();
    expect(onboardingApi.updateOnboarding.mock.calls[0]?.[0]).toEqual({
      welcomeDismissedFor: "0199aabb-1111-7111-8111-00000000000a",
    });
    expect(localStorage.getItem("mo-onboarding")).toBeNull();
  });

  it("explains each stage of the guided first video until dismissed", async () => {
    const user = userEvent.setup();
    onboardingApi.readOnboarding.mockResolvedValue({ ...freshOnboarding, tourStarted: true });
    renderWithQuery(<FirstRunTip stage="storyboard" />);
    const tip = await screen.findByRole("complementary", { name: "Guided first video" });
    expect(tip).toHaveTextContent("Step 2 of 4: review the storyboard");
    expect(within(tip).queryByRole("heading")).not.toBeInTheDocument();
    await user.click(within(tip).getByRole("button", { name: "Hide tips" }));
    expect(
      screen.queryByRole("complementary", { name: "Guided first video" }),
    ).not.toBeInTheDocument();
    expect(onboardingApi.updateOnboarding.mock.calls[0]?.[0]).toEqual({ tourDismissed: true });
  });

  it("follows the account: a tour dismissed on another device stays hidden", async () => {
    onboardingApi.readOnboarding.mockResolvedValue({
      ...freshOnboarding,
      tourStarted: true,
      tourDismissed: true,
    });
    renderWithQuery(<FirstRunTip stage="storyboard" />);
    await waitFor(() => {
      expect(onboardingApi.readOnboarding).toHaveBeenCalled();
    });
    expect(
      screen.queryByRole("complementary", { name: "Guided first video" }),
    ).not.toBeInTheDocument();
  });

  it("moves the old browser tour state to the account once and removes the key", async () => {
    localStorage.setItem(
      "mo-onboarding",
      JSON.stringify({
        state: {
          guideStarted: true,
          guideDismissed: false,
          welcomeDismissedFor: "0199aabb-1111-7111-8111-00000000000b",
        },
        version: 0,
      }),
    );
    onboardingApi.updateOnboarding.mockResolvedValue({
      tourStarted: true,
      tourDismissed: false,
      welcomeDismissedFor: "0199aabb-1111-7111-8111-00000000000b",
    });
    renderWithQuery(<FirstRunTip stage="create" />);
    const tip = await screen.findByRole("complementary", { name: "Guided first video" });
    expect(tip).toHaveTextContent("Step 1 of 4");
    expect(onboardingApi.updateOnboarding).toHaveBeenCalledTimes(1);
    expect(onboardingApi.updateOnboarding).toHaveBeenCalledWith({
      tourStarted: true,
      welcomeDismissedFor: "0199aabb-1111-7111-8111-00000000000b",
    });
    expect(localStorage.getItem("mo-onboarding")).toBeNull();
  });

  it("maps job statuses to guide stages", () => {
    expect(guideStageForStatus("awaiting_approval")).toBe("storyboard");
    expect(guideStageForStatus("rendering")).toBe("rendering");
    expect(guideStageForStatus("completed")).toBe("completed");
    expect(guideStageForStatus("failed")).toBeNull();
  });

  it("explains the new job admission limits", () => {
    const error = new ApiError({
      kind: "http",
      status: 429,
      code: "daily_credit_limit_reached",
      title: "Limit",
      detail: null,
      extensions: { remaining: 12, resetsAt: "2026-11-06T00:00:00Z" },
    });
    expect(generationErrorMessage(error)).toMatch(/You have 12 credits left today/);
    expect(
      generationErrorMessage(
        new ApiError({
          kind: "http",
          status: 503,
          code: "generation_paused",
          title: "Paused",
          detail: null,
        }),
      ),
    ).toMatch(/new videos are paused/);
  });
});

describe("moderation report detail", () => {
  it("offers the actions that apply and sends an audited resolution", async () => {
    const user = userEvent.setup();
    moderationApi.getReport.mockResolvedValue(reportDetail());
    moderationApi.actOnReport.mockResolvedValue(
      reportDetail({ status: "actioned", action: "share_link_disabled" }),
    );
    renderWithQuery(<ReportDetailView reportId={REPORT_ID} />);
    expect(await screen.findByText("How volcanoes erupt")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Suspend owner" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dismiss" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Disable share link" }));
    const dialog = screen.getByRole("alertdialog", {
      name: "Disable the public link of this video?",
    });
    await user.type(
      within(dialog).getByRole("textbox", { name: "Resolution (optional)" }),
      "Graphic violence",
    );
    await user.click(within(dialog).getByRole("button", { name: "Disable share link" }));
    await waitFor(() => {
      expect(moderationApi.actOnReport).toHaveBeenCalledWith({
        reportId: REPORT_ID,
        action: "disable-share-link",
        resolution: "Graphic violence",
        hours: null,
      });
    });
  });

  it("bounds the limit hours", async () => {
    const user = userEvent.setup();
    moderationApi.getReport.mockResolvedValue(reportDetail());
    renderWithQuery(<ReportDetailView reportId={REPORT_ID} />);
    await user.click(await screen.findByRole("button", { name: "Apply limits" }));
    const dialog = screen.getByRole("alertdialog", { name: "Pause new videos for the owner?" });
    const hours = within(dialog).getByRole("spinbutton", { name: "Hours" });
    await user.clear(hours);
    await user.type(hours, "721");
    await user.click(within(dialog).getByRole("button", { name: "Apply limits" }));
    expect(
      await within(dialog).findByText("Enter a whole number of hours from 1 to 720."),
    ).toBeInTheDocument();
    expect(moderationApi.actOnReport).not.toHaveBeenCalled();
  });

  it("only reports the outcome of a handled report", async () => {
    moderationApi.getReport.mockResolvedValue(
      reportDetail({ status: "dismissed", handledAt: "2026-11-04T12:00:00Z" }),
    );
    renderWithQuery(<ReportDetailView reportId={REPORT_ID} />);
    expect(await screen.findByText(/This report was dismissed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dismiss" })).not.toBeInTheDocument();
  });
});
