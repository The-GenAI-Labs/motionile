import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PublicationDetail } from "@/features/publishing/components/publications/publication-detail";
import type { PublicationConnection } from "@/features/publishing/types/publication.types";
import { ApiError } from "@/lib/api/api-error";

import {
  DEVTO_TARGET_ID,
  publication,
  PUBLICATION_ID,
  summary,
  target,
  YOUTUBE_TARGET_ID,
} from "./publication-fixtures";
import { renderWithQuery } from "./render-with-query";

const api = vi.hoisted(() => ({
  getPublication: vi.fn(),
  cancelPublication: vi.fn(),
  retryTarget: vi.fn(),
  resolveTarget: vi.fn(),
  listPublications: vi.fn(),
}));
const stream = vi.hoisted(() => ({ followPublicationEvents: vi.fn() }));

vi.mock("@/features/publishing/api/publications.api", () => api);
vi.mock("@/features/publishing/api/publication-events.api", () => stream);

const problem = (code: string, status: number, extensions: Record<string, number> = {}) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null, extensions });

const open = async () => {
  const view = renderWithQuery(<PublicationDetail publicationId={PUBLICATION_ID} />);
  await screen.findByRole("heading", { level: 1, name: "Publication" });
  return view;
};

const card = (name: string) => screen.getByRole("article", { name });

const failedYoutube = target({
  status: "failed",
  stage: "uploading",
  externalUrl: null,
  publishedAt: null,
  errorClass: "rejected",
  lastError: "The video violates a community guideline.",
  lastErrorCode: "video_rejected",
  creditsCharged: 0,
});

const unknownYoutube = target({
  status: "unknown",
  stage: "unknown",
  externalUrl: null,
  publishedAt: null,
  errorClass: "transient",
  lastError: "The platform timed out after the upload.",
  lastErrorCode: "publish_timeout",
  creditsCharged: 0,
});

const failedView = publication({
  status: "partially_failed",
  summary: summary({ total: 1, failed: 1 }),
  targets: [failedYoutube],
});

beforeEach(() => {
  vi.clearAllMocks();
  api.getPublication.mockResolvedValue(publication());
  stream.followPublicationEvents.mockImplementation(() => new Promise<void>(() => undefined));
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("publication detail", () => {
  it("shows the summary, the credit totals and a link to the live post", async () => {
    await open();

    expect(screen.getByText("Completed")).toBeInTheDocument();
    const totals = within(screen.getByRole("region", { name: "Summary" }));
    expect(totals.getByText("Credits charged").nextSibling).toHaveTextContent("12");
    expect(totals.getByText("Published").nextSibling).toHaveTextContent("1");

    const youtube = within(card("YouTube · Explainers Channel"));
    expect(youtube.getByText("Published")).toBeInTheDocument();
    const link = youtube.getByRole("link", { name: /View the post on YouTube/ });
    expect(link).toHaveAttribute("href", "https://www.youtube.com/watch?v=abc123");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(screen.getByRole("link", { name: "View the video" })).toHaveAttribute(
      "href",
      expect.stringContaining("/jobs/"),
    );
  });

  it("never renders a live link that is not http or https", async () => {
    api.getPublication.mockResolvedValue(
      publication({ targets: [target({ externalUrl: "javascript:alert(1)" })] }),
    );
    await open();

    expect(
      within(card("YouTube · Explainers Channel")).queryByRole("link", {
        name: /View the post/,
      }),
    ).not.toBeInTheDocument();
  });

  it("explains warnings in plain language", async () => {
    api.getPublication.mockResolvedValue(
      publication({
        targets: [target({ warnings: ["thumbnail_not_permitted", "captions_failed"] })],
      }),
    );
    await open();

    const notes = within(screen.getByRole("list", { name: "Notes about the YouTube post" }));
    expect(notes.getByText(/only allows custom thumbnails on verified channels/)).toBeVisible();
    expect(notes.getByText(/captions could not be uploaded/)).toBeVisible();
  });

  it("shows a pending blog as waiting for the video it embeds", async () => {
    api.getPublication.mockResolvedValue(
      publication({
        status: "publishing",
        summary: summary({ total: 2, inFlight: 2 }),
        targets: [
          target({ status: "uploading", stage: "uploading", externalUrl: null }),
          target({
            id: DEVTO_TARGET_ID,
            platform: "devto",
            account: null,
            status: "pending",
            stage: null,
            dependsOn: [YOUTUBE_TARGET_ID],
            externalUrl: null,
            publishedAt: null,
          }),
        ],
      }),
    );
    await open();

    const blog = within(card("DEV Community"));
    expect(blog.getByText("Waiting")).toBeInTheDocument();
    expect(blog.getByText(/Waiting for YouTube to finish first/)).toBeInTheDocument();
    expect(within(card("YouTube · Explainers Channel")).getByText("Uploading")).toBeInTheDocument();
    expect(
      within(card("YouTube · Explainers Channel")).getByText("Uploading the video."),
    ).toBeVisible();
  });

  it("tells the user when the platform asked for a later retry", async () => {
    api.getPublication.mockResolvedValue(
      publication({
        status: "publishing",
        summary: summary({ total: 1, inFlight: 1 }),
        targets: [
          target({
            status: "pending",
            stage: "waiting",
            externalUrl: null,
            publishedAt: null,
            errorClass: "rate_limited",
            lastError: "Too many uploads today.",
            nextAttemptAt: "2026-11-03T11:00:00.000Z",
          }),
        ],
      }),
    );
    await open();

    const youtube = within(card("YouTube · Explainers Channel"));
    expect(youtube.getByText(/Trying again at/)).toBeInTheDocument();
    expect(youtube.getByText("The platform asked us to slow down")).toBeInTheDocument();
  });

  it("reports a missing publication with a way back", async () => {
    api.getPublication.mockRejectedValue(problem("publication_not_found", 404));
    renderWithQuery(<PublicationDetail publicationId={PUBLICATION_ID} />);

    const alert = await screen.findByRole("alert");

    expect(alert).toHaveTextContent("does not exist");
    expect(within(alert).getByRole("link", { name: "All publications" })).toHaveAttribute(
      "href",
      "/publications",
    );
  });

  it("offers a retry when the publication cannot be loaded", async () => {
    api.getPublication.mockRejectedValueOnce(problem("service_unavailable", 503));
    renderWithQuery(<PublicationDetail publicationId={PUBLICATION_ID} />);

    const alert = await screen.findByRole("alert");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Publication" })).toBeVisible();
  });
});

describe("live connection", () => {
  const withState = (state: PublicationConnection) => {
    stream.followPublicationEvents.mockImplementation(
      (_id: string, handlers: { onState: (value: PublicationConnection) => void }) => {
        handlers.onState(state);
        return new Promise<void>(() => undefined);
      },
    );
    api.getPublication.mockResolvedValue(
      publication({ status: "publishing", summary: summary({ total: 1, inFlight: 1 }) }),
    );
  };

  it.each([
    ["live", /updates as the platforms respond/],
    ["reconnecting", /Reconnecting/],
    ["polling", /Checking for changes every few seconds/],
  ] as const)("announces the %s state politely", async (state, text) => {
    withState(state);
    await open();

    expect(await screen.findByRole("status")).toHaveTextContent(text);
  });

  it("shows no connection message once the publication has settled", async () => {
    await open();

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});

describe("retrying a failed post", () => {
  beforeEach(() => {
    api.getPublication.mockResolvedValue(failedView);
  });

  it("shows the classified error with the platform message", async () => {
    await open();

    const youtube = within(card("YouTube · Explainers Channel"));
    expect(youtube.getByText("Failed")).toBeInTheDocument();
    expect(youtube.getByText("Declined by the platform")).toBeInTheDocument();
    expect(youtube.getByText("The video violates a community guideline.")).toBeInTheDocument();
    expect(youtube.getByText("video_rejected")).toBeInTheDocument();
  });

  it("warns that retrying reserves credits again and sends one idempotency key", async () => {
    api.retryTarget.mockResolvedValue(
      publication({
        status: "publishing",
        summary: summary({ total: 1, inFlight: 1, creditsReserved: 12 }),
        targets: [target({ status: "pending", stage: "claimed", externalUrl: null })],
      }),
    );
    await open();
    const youtube = within(card("YouTube · Explainers Channel"));
    expect(youtube.getByText(/Retrying reserves the credits for this post again/)).toBeVisible();

    await userEvent.click(youtube.getByRole("button", { name: "Retry YouTube" }));

    await waitFor(() => {
      expect(api.retryTarget).toHaveBeenCalledTimes(1);
    });
    const sent = api.retryTarget.mock.calls[0]?.[0] as {
      publicationId: string;
      targetId: string;
      idempotencyKey: string;
    };
    expect(sent.publicationId).toBe(PUBLICATION_ID);
    expect(sent.targetId).toBe(YOUTUBE_TARGET_ID);
    expect(sent.idempotencyKey).toMatch(/^[\x21-\x7E]{8,}$/);
    expect(await within(card("YouTube · Explainers Channel")).findByText("Pending")).toBeVisible();
    expect(
      within(screen.getByRole("region", { name: "Summary" })).getByText("Credits reserved")
        .nextSibling,
    ).toHaveTextContent("12");
  });

  it("explains a shortfall of credits", async () => {
    api.retryTarget.mockRejectedValue(problem("insufficient_credits", 402, { shortfall: 7 }));
    await open();

    await userEvent.click(screen.getByRole("button", { name: "Retry YouTube" }));

    expect(await screen.findByText("You need 7 more credits to try this again.")).toBeVisible();
  });

  it("shows the amounts when a retry is refused for credits", async () => {
    api.retryTarget.mockRejectedValue(
      problem("insufficient_credits", 402, { available: 5, required: 12, shortfall: 7 }),
    );
    await open();

    await userEvent.click(screen.getByRole("button", { name: "Retry YouTube" }));

    const text = await screen.findByText("You need 7 more credits to try this again.");
    const failure = text.closest('[role="alert"]');
    expect(failure).toHaveTextContent("Needed to reserve12");
    expect(failure).toHaveTextContent("Available5");
    expect(failure).toHaveTextContent("Short by7");
    expect(
      within(failure as HTMLElement).getByRole("link", { name: "Buy credits" }),
    ).toHaveAttribute("href", "/billing/credits");
  });

  it("reuses the key after a temporary failure and renews it after a refusal", async () => {
    api.retryTarget
      .mockRejectedValueOnce(problem("service_unavailable", 503))
      .mockRejectedValueOnce(problem("target_not_retryable", 409))
      .mockRejectedValueOnce(problem("target_not_retryable", 409));
    await open();
    const retry = screen.getByRole("button", { name: "Retry YouTube" });

    await userEvent.click(retry);
    await screen.findByText(/temporarily unavailable/);
    await userEvent.click(retry);
    await screen.findByText(/cannot be retried right now/);
    await userEvent.click(retry);

    await waitFor(() => {
      expect(api.retryTarget).toHaveBeenCalledTimes(3);
    });
    const keys = api.retryTarget.mock.calls.map(
      (call) => (call[0] as { idempotencyKey: string }).idempotencyKey,
    );
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[1]);
  });

  it("links to the connections page when the account needs reconnecting", async () => {
    api.getPublication.mockResolvedValue(
      publication({
        status: "failed",
        summary: summary({ total: 1, failed: 1 }),
        targets: [
          {
            ...failedYoutube,
            errorClass: "auth",
            account: {
              id: failedYoutube.accountId,
              handle: "@explainers",
              displayName: "Explainers Channel",
              avatarUrl: null,
              status: "expired",
            },
          },
        ],
      }),
    );
    await open();

    expect(screen.getByText("Account access problem")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reconnect YouTube" })).toHaveAttribute(
      "href",
      "/settings/connections",
    );
  });
});

describe("resolving an unknown outcome", () => {
  beforeEach(() => {
    api.getPublication.mockResolvedValue(
      publication({
        status: "partially_failed",
        summary: summary({ total: 1, unknown: 1 }),
        targets: [unknownYoutube],
      }),
    );
  });

  const openDialog = async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Resolve the YouTube outcome" }));
    return screen.findByRole("dialog", { name: "What happened to your YouTube post?" });
  };

  it("explains that the outcome could not be confirmed", async () => {
    await open();

    const youtube = within(card("YouTube · Explainers Channel"));
    expect(youtube.getByText("Unknown")).toBeInTheDocument();
    expect(youtube.getByText(/could not confirm whether the post went live/)).toBeVisible();
  });

  it("refuses a link that is not a public https address", async () => {
    const dialog = await openDialog();

    await userEvent.type(
      within(dialog).getByLabelText("Link to the post"),
      "http://example.com/post/1",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as published" }));

    expect(await within(dialog).findByText(/starting with https/)).toBeVisible();
    expect(api.resolveTarget).not.toHaveBeenCalled();
  });

  it("marks the post as published with its link", async () => {
    api.resolveTarget.mockResolvedValue(
      publication({
        targets: [
          target({
            externalUrl: "https://www.youtube.com/watch?v=found",
            resolution: "user_marked_published",
          }),
        ],
      }),
    );
    const dialog = await openDialog();

    await userEvent.type(
      within(dialog).getByLabelText("Link to the post"),
      "https://www.youtube.com/watch?v=found",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as published" }));

    await waitFor(() => {
      expect(api.resolveTarget).toHaveBeenCalledTimes(1);
    });
    const sent = api.resolveTarget.mock.calls[0]?.[0] as {
      publicationId: string;
      targetId: string;
      request: unknown;
      idempotencyKey: string;
    };
    expect(sent.publicationId).toBe(PUBLICATION_ID);
    expect(sent.targetId).toBe(YOUTUBE_TARGET_ID);
    expect(sent.request).toEqual({
      outcome: "published",
      url: "https://www.youtube.com/watch?v=found",
    });
    expect(sent.idempotencyKey).not.toBe("");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    const youtube = within(card("YouTube · Explainers Channel"));
    expect(await youtube.findByText(/You marked this post as published/)).toBeVisible();
    expect(youtube.getByRole("link", { name: /View the post on YouTube/ })).toHaveAttribute(
      "href",
      "https://www.youtube.com/watch?v=found",
    );
  });

  it("retries instead, and says that credits are reserved again", async () => {
    api.resolveTarget.mockResolvedValue(
      publication({
        status: "publishing",
        summary: summary({ total: 1, inFlight: 1 }),
        targets: [target({ status: "pending", externalUrl: null, resolution: "user_retried" })],
      }),
    );
    const dialog = await openDialog();
    expect(within(dialog).getByText(/reserves the credits for this post again/)).toBeVisible();

    await userEvent.click(within(dialog).getByRole("button", { name: "Retry publishing" }));

    await waitFor(() => {
      expect(api.resolveTarget).toHaveBeenCalledWith(
        expect.objectContaining({ request: { outcome: "retry" } }),
      );
    });
    expect(await within(card("YouTube · Explainers Channel")).findByText("Pending")).toBeVisible();
  });

  it("shows the amounts in the dialog when retrying is refused for credits", async () => {
    api.resolveTarget.mockRejectedValue(
      problem("insufficient_credits", 402, { available: 3, required: 12, shortfall: 9 }),
    );
    const dialog = await openDialog();

    await userEvent.click(within(dialog).getByRole("button", { name: "Retry publishing" }));

    const text = await within(dialog).findByText("You need 9 more credits to try this again.");
    const failure = text.closest('[role="alert"]');
    expect(failure).toHaveTextContent("Needed to reserve12");
    expect(failure).toHaveTextContent("Available3");
    expect(failure).toHaveTextContent("Short by9");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("keeps the dialog open and explains a refusal", async () => {
    api.resolveTarget.mockRejectedValue(problem("target_not_resolvable", 409));
    const dialog = await openDialog();

    await userEvent.click(within(dialog).getByRole("button", { name: "Retry publishing" }));

    expect(await within(dialog).findByText(/already settled/)).toBeVisible();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

describe("cancelling a scheduled publication", () => {
  const scheduled = publication({
    status: "scheduled",
    scheduledAt: "2026-11-06T10:00:00.000Z",
    timezone: "Asia/Kolkata",
    summary: summary({ total: 1, pending: 1, creditsReserved: 12 }),
    startedAt: null,
    completedAt: null,
    targets: [target({ status: "pending", stage: null, externalUrl: null, publishedAt: null })],
  });

  beforeEach(() => {
    api.getPublication.mockResolvedValue(scheduled);
  });

  it("shows the schedule in the stored time zone", async () => {
    await open();

    const time = screen.getByText(/\(Asia\/Kolkata\)/);
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveTextContent("3:30");
    expect(time).toHaveAttribute("datetime", "2026-11-06T10:00:00.000Z");
    expect(screen.getByText("Scheduled for")).toBeInTheDocument();
  });

  it("asks for confirmation, then cancels and releases the reservation", async () => {
    api.cancelPublication.mockResolvedValue(
      publication({
        ...scheduled,
        status: "cancelled",
        cancelledAt: "2026-11-03T10:10:00.000Z",
        summary: summary({ total: 1, cancelled: 1 }),
        targets: [target({ status: "cancelled", externalUrl: null, publishedAt: null })],
      }),
    );
    await open();

    await userEvent.click(screen.getByRole("button", { name: "Cancel publication" }));
    const dialog = await screen.findByRole("alertdialog", {
      name: "Cancel this scheduled publication?",
    });
    expect(api.cancelPublication).not.toHaveBeenCalled();
    expect(within(dialog).getByText(/credits reserved for it are released/)).toBeVisible();

    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, cancel it" }));

    await waitFor(() => {
      expect(api.cancelPublication).toHaveBeenCalledWith(PUBLICATION_ID);
    });
    expect(await screen.findByText(/cancelled and nothing was posted/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Cancel publication" })).not.toBeInTheDocument();
  });

  it("keeps the confirmation open and explains why cancelling failed", async () => {
    api.cancelPublication.mockRejectedValue(problem("publication_not_cancellable", 409));
    await open();

    await userEvent.click(screen.getByRole("button", { name: "Cancel publication" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, cancel it" }));

    expect(await within(dialog).findByText(/may already have started/)).toBeVisible();
  });

  it("offers no cancel for a publication that is already running", async () => {
    api.getPublication.mockResolvedValue(
      publication({ status: "publishing", summary: summary({ total: 1, inFlight: 1 }) }),
    );
    await open();

    expect(screen.queryByRole("button", { name: "Cancel publication" })).not.toBeInTheDocument();
  });
});
