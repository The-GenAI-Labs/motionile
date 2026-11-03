import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DeletionRequestStatus } from "@/features/publishing/components/deletion-request-status";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";

const navigation = vi.hoisted(() => ({ params: new URLSearchParams() }));
const api = vi.hoisted(() => ({ getDeletionStatus: vi.fn() }));

vi.mock("next/navigation", () => ({ useSearchParams: () => navigation.params }));
vi.mock("@/features/publishing/api/platforms.api", () => api);

const CODE = "mo_del_7Gk2-pQ9x";

const completed = (overrides: Record<string, unknown> = {}) => ({
  accountsRemoved: 2,
  completedAt: "2026-11-03T10:00:00.000Z",
  confirmationCode: CODE,
  source: "meta",
  status: "completed",
  ...overrides,
});

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

beforeEach(() => {
  vi.clearAllMocks();
  navigation.params = new URLSearchParams({ code: CODE });
  api.getDeletionStatus.mockResolvedValue(completed());
});

describe("deletion request status", () => {
  it("looks the confirmation code up and shows the completed request", async () => {
    renderWithQuery(<DeletionRequestStatus />);

    const status = screen.getByRole("region", { name: "Deletion request status" });
    expect(within(status).getByText(CODE)).toBeInTheDocument();
    expect(within(status).getByText("Checking the status of this request.")).toBeVisible();

    expect(await within(status).findByText(/Completed on/)).toHaveTextContent(
      "The request came from Meta and 2 connected accounts were removed.",
    );
    expect(api.getDeletionStatus).toHaveBeenCalledWith(CODE);
  });

  it("words one account and a request from Threads", async () => {
    api.getDeletionStatus.mockResolvedValue(completed({ accountsRemoved: 1, source: "threads" }));
    renderWithQuery(<DeletionRequestStatus />);

    expect(await screen.findByText(/Completed on/)).toHaveTextContent(
      "came from Threads and 1 connected account was removed.",
    );
  });

  it("says a request that is not known yet may still arrive, and checks again on request", async () => {
    api.getDeletionStatus.mockRejectedValueOnce(problem("deletion_request_not_found", 404));
    renderWithQuery(<DeletionRequestStatus />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We have no request with this code yet");

    await userEvent.click(within(alert).getByRole("button", { name: "Check again" }));

    expect(await screen.findByText(/Completed on/)).toBeVisible();
  });

  it("asks the user to try later when the lookup fails", async () => {
    api.getDeletionStatus.mockRejectedValue(problem("rate_limited", 429));
    renderWithQuery(<DeletionRequestStatus />);

    expect(await screen.findByRole("alert")).toHaveTextContent("could not check the status");
  });

  it("does not call the server for a code that does not look right", () => {
    navigation.params = new URLSearchParams({ code: "<script>alert(1)</script>" });
    renderWithQuery(<DeletionRequestStatus />);

    expect(screen.getByRole("alert")).toHaveTextContent("does not look right");
    expect(api.getDeletionStatus).not.toHaveBeenCalled();
  });

  it("shows nothing without a code", () => {
    navigation.params = new URLSearchParams();
    renderWithQuery(<DeletionRequestStatus />);

    expect(screen.queryByRole("region")).not.toBeInTheDocument();
    expect(api.getDeletionStatus).not.toHaveBeenCalled();
  });
});
