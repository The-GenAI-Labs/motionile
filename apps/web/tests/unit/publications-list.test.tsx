import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PublicationsList } from "@/features/publishing/components/publications/publications-list";
import { ApiError } from "@/lib/api/api-error";

import {
  JOB_ID,
  OTHER_PUBLICATION_ID,
  PUBLICATION_ID,
  publicationItem,
  summary,
} from "./publication-fixtures";
import { renderWithQuery } from "./render-with-query";
import { nth } from "./test-helpers";

const api = vi.hoisted(() => ({ listPublications: vi.fn() }));

vi.mock("@/features/publishing/api/publications.api", () => api);

const withNuqs = (ui: ReactElement, searchParams = "") => (
  <NuqsTestingAdapter searchParams={searchParams} hasMemory>
    {ui}
  </NuqsTestingAdapter>
);

const open = (searchParams = "") => renderWithQuery(withNuqs(<PublicationsList />, searchParams));

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
  api.listPublications.mockResolvedValue({ items: [publicationItem()], nextCursor: null });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("publications list", () => {
  it("lists publications with status, platforms, progress and credits", async () => {
    api.listPublications.mockResolvedValue({
      items: [
        publicationItem(),
        publicationItem({
          id: OTHER_PUBLICATION_ID,
          status: "scheduled",
          platforms: ["linkedin"],
          scheduledAt: "2026-11-06T10:00:00.000Z",
          timezone: "Asia/Kolkata",
          summary: summary({ total: 1, pending: 1 }),
        }),
      ],
      nextCursor: null,
    });
    open();

    const table = await screen.findByRole("region", { name: "Publications" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    const first = within(nth(rows, 1));
    expect(first.getByText("Completed")).toBeInTheDocument();
    expect(first.getByText("YouTube, DEV Community")).toBeInTheDocument();
    expect(first.getByText("2 of 2")).toBeInTheDocument();
    expect(first.getByText("14")).toBeInTheDocument();
    expect(first.getByRole("link", { name: /Open the publication from/ })).toHaveAttribute(
      "href",
      `/publications/${PUBLICATION_ID}`,
    );
    expect(first.getByRole("link", { name: "View the video" })).toHaveAttribute(
      "href",
      `/jobs/${JOB_ID}`,
    );
    const second = within(nth(rows, 2));
    expect(second.getByText(/\(Asia\/Kolkata\)/)).toBeInTheDocument();
    expect(second.getByText("Scheduled")).toBeInTheDocument();
  });

  it("shows an empty state that leads to the library", async () => {
    api.listPublications.mockResolvedValue({ items: [], nextCursor: null });
    open();

    const empty = await screen.findByRole("region", { name: "Nothing published yet" });

    expect(within(empty).getByRole("link", { name: "Go to your library" })).toHaveAttribute(
      "href",
      "/library",
    );
    expect(screen.queryByRole("region", { name: "Publication filters" })).not.toBeInTheDocument();
  });

  it("loads the next page with the cursor", async () => {
    api.listPublications
      .mockResolvedValueOnce({ items: [publicationItem()], nextCursor: "next-1" })
      .mockResolvedValueOnce({
        items: [publicationItem({ id: OTHER_PUBLICATION_ID, platforms: ["x"] })],
        nextCursor: null,
      });
    open();

    await userEvent.click(await screen.findByRole("button", { name: "Load more" }));

    expect(await screen.findByText("X")).toBeInTheDocument();
    expect(api.listPublications).toHaveBeenLastCalledWith({}, "next-1");
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  it("filters by status and keeps the filters while the results reload", async () => {
    open();
    await screen.findByRole("region", { name: "Publications" });

    await userEvent.selectOptions(screen.getByLabelText("Status"), "failed");

    await waitFor(() => {
      expect(api.listPublications).toHaveBeenLastCalledWith({ status: "failed" }, undefined);
    });
    expect(screen.getByLabelText("Status")).toHaveValue("failed");
  });

  it("filters by video once the id is a valid identifier", async () => {
    open();
    await screen.findByRole("region", { name: "Publications" });

    await userEvent.type(screen.getByLabelText("Video ID"), "not-an-id");
    expect(api.listPublications).toHaveBeenCalledTimes(1);

    await userEvent.clear(screen.getByLabelText("Video ID"));
    await userEvent.type(screen.getByLabelText("Video ID"), JOB_ID);

    await waitFor(() => {
      expect(api.listPublications).toHaveBeenLastCalledWith({ jobId: JOB_ID }, undefined);
    });
  });

  it("starts from the filters in the address", async () => {
    open(`status=scheduled&job=${JOB_ID}`);

    await waitFor(() => {
      expect(api.listPublications).toHaveBeenCalledWith(
        { status: "scheduled", jobId: JOB_ID },
        undefined,
      );
    });
    expect(screen.getByLabelText("Status")).toHaveValue("scheduled");
  });

  it("explains that nothing matches the filters, and clears them", async () => {
    api.listPublications.mockResolvedValue({ items: [], nextCursor: null });
    open("status=cancelled");

    expect(await screen.findByText("No publications match these filters.")).toBeInTheDocument();

    api.listPublications.mockResolvedValue({ items: [publicationItem()], nextCursor: null });
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(await screen.findByRole("region", { name: "Publications" })).toBeInTheDocument();
    expect(screen.getByLabelText("Status")).toHaveValue("");
  });

  it("offers a retry when the list cannot be loaded", async () => {
    api.listPublications.mockRejectedValueOnce(
      new ApiError({
        kind: "http",
        status: 503,
        code: "service_unavailable",
        title: "x",
        detail: null,
      }),
    );
    open();

    const alert = await screen.findByRole("alert");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("region", { name: "Publications" })).toBeInTheDocument();
  });
});
