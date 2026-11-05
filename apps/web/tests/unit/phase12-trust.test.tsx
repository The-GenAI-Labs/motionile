import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConfirmationView } from "@/features/mcp-confirmations/components/confirmation-view";
import { ReportDialog } from "@/features/reports/components/report-dialog";
import { VoiceMisuseReport } from "@/features/reports/components/voice-misuse-report";
import { extractShareSlug } from "@/features/reports/schemas/reports.schema";
import { ContactForm } from "@/features/support/components/contact-form";
import { ApiError } from "@/lib/api/api-error";

import { CONFIRMATION_TOKEN, SHARE_SLUG } from "./phase12-fixtures";
import { renderWithQuery } from "./render-with-query";

const reportsApi = vi.hoisted(() => ({ createReport: vi.fn() }));
const supportApi = vi.hoisted(() => ({ sendContactMessage: vi.fn() }));
const confirmationsApi = vi.hoisted(() => ({
  readConfirmation: vi.fn(),
  confirmAction: vi.fn(),
  declineAction: vi.fn(),
}));
const session = vi.hoisted(() => ({ expiry: null as number | null }));

vi.mock("@/features/reports/api/reports.api", () => reportsApi);
vi.mock("@/features/support/api/support.api", () => supportApi);
vi.mock("@/features/mcp-confirmations/api/mcp-confirmations.api", () => confirmationsApi);
vi.mock("@/lib/auth/cookies", () => ({
  readAccessExpiry: () => session.expiry,
  readCookie: () => null,
}));
vi.mock("@/components/shared/turnstile-field", () => ({
  TurnstileField: ({
    onToken,
    resetKey,
  }: {
    onToken: (value: string) => void;
    resetKey: number;
  }) => {
    useEffect(() => {
      onToken("turnstile-token");
    }, [onToken, resetKey]);
    return <p>Security check</p>;
  },
}));

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

beforeEach(() => {
  vi.clearAllMocks();
  session.expiry = null;
  reportsApi.createReport.mockResolvedValue({ status: "received" });
  supportApi.sendContactMessage.mockResolvedValue({ status: "received" });
});

describe("report dialog", () => {
  const openDialog = async () => {
    const user = userEvent.setup();
    renderWithQuery(<ReportDialog shareSlug={SHARE_SLUG} />);
    await user.click(screen.getByRole("button", { name: "Report" }));
    return { user, dialog: screen.getByRole("dialog", { name: "Report this video" }) };
  };

  it("requires a reason and details for something else", async () => {
    const { user, dialog } = await openDialog();
    await user.click(within(dialog).getByRole("button", { name: "Send report" }));
    expect(await within(dialog).findByText("Choose a reason.")).toBeInTheDocument();
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Reason" }), "other");
    await user.click(within(dialog).getByRole("button", { name: "Send report" }));
    expect(
      await within(dialog).findByText("Describe what is wrong so a moderator can review it."),
    ).toBeInTheDocument();
    expect(reportsApi.createReport).not.toHaveBeenCalled();
  });

  it("sends a signed-out report with Turnstile and an optional email", async () => {
    const { user, dialog } = await openDialog();
    expect(within(dialog).getByText("Security check")).toBeInTheDocument();
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Reason" }), "copyright");
    await user.type(within(dialog).getByRole("textbox", { name: "Details" }), "My animation");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Your email (optional)" }),
      "owner@example.com",
    );
    await user.click(within(dialog).getByRole("button", { name: "Send report" }));
    expect(await screen.findByRole("dialog", { name: "Report sent" })).toBeInTheDocument();
    expect(reportsApi.createReport).toHaveBeenCalledWith({
      input: {
        shareSlug: SHARE_SLUG,
        reason: "copyright",
        details: "My animation",
        email: "owner@example.com",
      },
      turnstileToken: "turnstile-token",
      signedIn: false,
    });
  });

  it("skips Turnstile and the email when signed in", async () => {
    session.expiry = Date.now() + 600_000;
    const { user, dialog } = await openDialog();
    expect(within(dialog).queryByText("Security check")).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole("textbox", { name: "Your email (optional)" }),
    ).not.toBeInTheDocument();
    await user.selectOptions(
      within(dialog).getByRole("combobox", { name: "Reason" }),
      "spam_or_scam",
    );
    await user.click(within(dialog).getByRole("button", { name: "Send report" }));
    await waitFor(() => {
      expect(reportsApi.createReport).toHaveBeenCalledWith({
        input: { shareSlug: SHARE_SLUG, reason: "spam_or_scam" },
        turnstileToken: null,
        signedIn: true,
      });
    });
  });

  it("explains rate limiting", async () => {
    reportsApi.createReport.mockRejectedValue(problem("rate_limited", 429));
    const { user, dialog } = await openDialog();
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Reason" }), "violence");
    await user.click(within(dialog).getByRole("button", { name: "Send report" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "You sent several reports in a short time.",
    );
  });
});

describe("voice misuse report", () => {
  it("extracts the share slug from a pasted link", async () => {
    const user = userEvent.setup();
    renderWithQuery(<VoiceMisuseReport />);
    const form = screen.getByRole("form", { name: "Report a misused voice" });
    await user.type(within(form).getByRole("textbox", { name: "Video link" }), "not a link");
    await user.click(within(form).getByRole("button", { name: "Send report" }));
    expect(
      await within(form).findByText(/Paste the link of a Motionile video page/),
    ).toBeInTheDocument();
    await user.clear(within(form).getByRole("textbox", { name: "Video link" }));
    await user.type(
      within(form).getByRole("textbox", { name: "Video link" }),
      `https://motionile.test/v/${SHARE_SLUG}`,
    );
    await user.type(
      within(form).getByRole("textbox", { name: "Whose voice is it, and what is wrong?" }),
      "It is my voice, I never agreed.",
    );
    await user.click(within(form).getByRole("button", { name: "Send report" }));
    expect(await within(form).findByRole("status")).toHaveTextContent("Report sent.");
    expect(reportsApi.createReport).toHaveBeenCalledWith({
      input: {
        shareSlug: SHARE_SLUG,
        reason: "voice_misuse",
        details: "It is my voice, I never agreed.",
      },
      turnstileToken: null,
      signedIn: true,
    });
  });

  it("accepts a bare slug or a path and rejects other pages", () => {
    expect(extractShareSlug(SHARE_SLUG)).toBe(SHARE_SLUG);
    expect(extractShareSlug(`/v/${SHARE_SLUG}`)).toBe(SHARE_SLUG);
    expect(extractShareSlug("https://motionile.test/library")).toBeNull();
    expect(extractShareSlug("https://motionile.test/v/short")).toBeNull();
  });
});

describe("contact form", () => {
  it("validates the fields and sends the message with Turnstile", async () => {
    const user = userEvent.setup();
    renderWithQuery(<ContactForm />);
    const form = screen.getByRole("form", { name: "Contact form" });
    expect(within(form).queryByText("Security check")).not.toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Send message" })).toBeDisabled();

    await user.click(within(form).getByRole("textbox", { name: "Name" }));
    expect(within(form).getByText("Security check")).toBeInTheDocument();
    await user.click(within(form).getByRole("button", { name: "Send message" }));
    expect(await within(form).findByText("Enter your name.")).toBeInTheDocument();
    expect(within(form).getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(supportApi.sendContactMessage).not.toHaveBeenCalled();

    await user.type(within(form).getByRole("textbox", { name: "Name" }), "Asha");
    await user.type(within(form).getByRole("textbox", { name: "Email" }), "asha@example.com");
    await user.type(within(form).getByRole("textbox", { name: "Subject" }), "Plans");
    await user.type(within(form).getByRole("textbox", { name: "Message" }), "Hello there");
    await user.click(within(form).getByRole("button", { name: "Send message" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Message sent");
    expect(supportApi.sendContactMessage).toHaveBeenCalledWith({
      input: { name: "Asha", email: "asha@example.com", subject: "Plans", body: "Hello there" },
      turnstileToken: "turnstile-token",
    });
  });
});

describe("MCP confirmation page", () => {
  const pending = {
    tool: "delete_video",
    title: "Delete “How volcanoes erupt”",
    message: "The video, its renditions and its share link are deleted permanently.",
    clientName: "Claude",
    expiresAt: "2026-11-05T10:30:00Z",
  };

  it("shows exactly what will happen and confirms it", async () => {
    const user = userEvent.setup();
    confirmationsApi.readConfirmation.mockResolvedValue(pending);
    confirmationsApi.confirmAction.mockResolvedValue({
      tool: "delete_video",
      status: "done",
      message: "The video was deleted.",
    });
    renderWithQuery(<ConfirmationView token={CONFIRMATION_TOKEN} />);
    expect(await screen.findByRole("heading", { name: pending.title })).toBeInTheDocument();
    expect(screen.getByText(pending.message)).toBeInTheDocument();
    expect(screen.getByText(/Requested by Claude/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("status", { name: "Done" })).toHaveTextContent(
      "The video was deleted.",
    );
    expect(confirmationsApi.confirmAction).toHaveBeenCalledWith(CONFIRMATION_TOKEN);
  });

  it("declines without doing anything", async () => {
    const user = userEvent.setup();
    confirmationsApi.readConfirmation.mockResolvedValue(pending);
    confirmationsApi.declineAction.mockResolvedValue(undefined);
    renderWithQuery(<ConfirmationView token={CONFIRMATION_TOKEN} />);
    await user.click(await screen.findByRole("button", { name: "Decline" }));
    expect(await screen.findByRole("status", { name: "Declined" })).toHaveTextContent(
      "Nothing happened.",
    );
    expect(confirmationsApi.confirmAction).not.toHaveBeenCalled();
  });

  it("explains a failed action with its next step", async () => {
    const user = userEvent.setup();
    confirmationsApi.readConfirmation.mockResolvedValue({ ...pending, tool: "publish" });
    confirmationsApi.confirmAction.mockResolvedValue({
      tool: "publish",
      status: "failed",
      message: "The publication could not start.",
      errorCode: "insufficient_credits",
    });
    renderWithQuery(<ConfirmationView token={CONFIRMATION_TOKEN} />);
    await user.click(await screen.findByRole("button", { name: "Confirm" }));
    const failure = await screen.findByRole("alert", { name: "Not completed" });
    expect(failure).toHaveTextContent("You do not have enough credits for this.");
    expect(within(failure).getByRole("link", { name: "Buy credits" })).toHaveAttribute(
      "href",
      "/billing/credits",
    );
  });

  it("explains an expired or used link", async () => {
    confirmationsApi.readConfirmation.mockRejectedValue(problem("mcp_confirmation_not_found", 404));
    renderWithQuery(<ConfirmationView token={CONFIRMATION_TOKEN} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This confirmation link has expired, was already used or belongs to another account.",
    );
  });
});
