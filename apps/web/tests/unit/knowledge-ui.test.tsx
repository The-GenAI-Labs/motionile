import { QueryClientProvider } from "@tanstack/react-query";
import { renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { KnowledgeLibrary } from "@/features/knowledge/components/knowledge-library";
import { SOURCE_POLL_INTERVAL_MS, useSources } from "@/features/knowledge/hooks/use-sources";
import { ApiError } from "@/lib/api/api-error";

import {
  DOCUMENT_ID,
  documentSource,
  failedSource,
  pendingSource,
  preview,
  publicSettings,
  READY_ID,
  source,
} from "./knowledge-fixtures";
import { makeTestQueryClient, renderWithQuery } from "./render-with-query";

const knowledgeApi = vi.hoisted(() => ({
  listSources: vi.fn(),
  addUrlSource: vi.fn(),
  uploadDocumentSource: vi.fn(),
  previewSource: vi.fn(),
  refreshSource: vi.fn(),
  deleteSource: vi.fn(),
}));
const platformApi = vi.hoisted(() => ({ publicSettings: vi.fn() }));

vi.mock("@/features/knowledge/api/knowledge.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...knowledgeApi,
}));
vi.mock("@/features/platform/api/platform.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...platformApi,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

const page = (...items: ReturnType<typeof source>[]) => ({ items, nextCursor: null });

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(560);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
  knowledgeApi.listSources.mockResolvedValue(
    page(source(), documentSource, pendingSource, failedSource),
  );
  platformApi.publicSettings.mockResolvedValue(publicSettings());
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const openLibrary = async () => {
  renderWithQuery(<KnowledgeLibrary />);
  return screen.findByRole("table", { name: "Knowledge sources" });
};

describe("knowledge sources table", () => {
  it("lists sources with status chips, the quota and user-facing failure text", async () => {
    const table = await openLibrary();

    const ready = within(within(table).getByRole("row", { name: /How DNS works/ }));
    expect(ready.getByText("Ready")).toBeInTheDocument();
    expect(ready.getByText("https://example.com/dns")).toBeInTheDocument();
    expect(ready.getByText("12 passages, 20 KB")).toBeInTheDocument();
    const document = within(within(table).getByRole("row", { name: /Lecture notes\.pdf/ }));
    expect(document.getByText("Document")).toBeInTheDocument();
    expect(document.getByText("40 passages, 2.0 MB")).toBeInTheDocument();
    const pending = within(within(table).getByRole("row", { name: /example\.com\/queued/ }));
    expect(pending.getByText("Queued")).toBeInTheDocument();
    const failed = within(within(table).getByRole("row", { name: /example\.com\/members/ }));
    expect(failed.getByText("Failed")).toBeInTheDocument();
    expect(
      failed.getByText("The page needs a sign-in or payment, so Motionile cannot read it."),
    ).toBeInTheDocument();
    expect(table).not.toHaveTextContent("internal text that must not be shown");
    expect(await screen.findByText("You are using 4 of 50 sources.")).toBeInTheDocument();
  });

  it("offers preview only for ready sources and refresh only for web pages that finished", async () => {
    const table = await openLibrary();

    expect(within(table).getByRole("button", { name: "Preview How DNS works" })).toBeVisible();
    expect(within(table).getByRole("button", { name: "Refresh How DNS works" })).toBeVisible();
    expect(
      within(table).queryByRole("button", { name: "Refresh Lecture notes.pdf" }),
    ).not.toBeInTheDocument();
    expect(
      within(table).queryByRole("button", { name: "Preview https://example.com/queued" }),
    ).not.toBeInTheDocument();
    expect(
      within(table).queryByRole("button", { name: "Refresh https://example.com/queued" }),
    ).not.toBeInTheDocument();
    expect(
      within(table).getByRole("button", { name: "Refresh https://example.com/members" }),
    ).toBeVisible();
  });

  it("shows an empty state and a retry when loading fails", async () => {
    const user = userEvent.setup();
    knowledgeApi.listSources.mockRejectedValueOnce(problem("invalid_cursor", 422));
    renderWithQuery(<KnowledgeLibrary />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The list changed while you were reading it. Reload it.");
    knowledgeApi.listSources.mockResolvedValue(page());
    await user.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("region", { name: "No sources yet" })).toBeVisible();
  });

  it("refreshes a web page", async () => {
    const user = userEvent.setup();
    knowledgeApi.refreshSource.mockResolvedValue(pendingSource);
    const table = await openLibrary();

    await user.click(within(table).getByRole("button", { name: "Refresh How DNS works" }));

    await waitFor(() => {
      expect(knowledgeApi.refreshSource).toHaveBeenCalledExactlyOnceWith(READY_ID);
    });
  });

  it("deletes a source only after confirmation", async () => {
    const user = userEvent.setup();
    knowledgeApi.deleteSource.mockResolvedValue(undefined);
    const table = await openLibrary();

    await user.click(within(table).getByRole("button", { name: "Delete Lecture notes.pdf" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Delete this source?" });
    expect(knowledgeApi.deleteSource).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Delete source" }));

    await waitFor(() => {
      expect(knowledgeApi.deleteSource).toHaveBeenCalledExactlyOnceWith(DOCUMENT_ID);
    });
  });

  it("shows why a delete failed and keeps the dialog open", async () => {
    const user = userEvent.setup();
    knowledgeApi.deleteSource.mockRejectedValue(problem("knowledge_source_not_found", 404));
    const table = await openLibrary();

    await user.click(within(table).getByRole("button", { name: "Delete How DNS works" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete source" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "This source no longer exists. Reload the list.",
    );
  });
});

describe("extracted text preview", () => {
  it("shows the passages and pages through them", async () => {
    const user = userEvent.setup();
    knowledgeApi.previewSource.mockImplementation((_id: string, offset: number) =>
      Promise.resolve(
        offset === 0
          ? preview()
          : preview({
              offset: 5,
              nextOffset: null,
              items: [
                {
                  position: 5,
                  heading: "Caching",
                  text: "Resolvers cache answers.",
                  tokenCount: 5,
                  flagged: false,
                },
              ],
            }),
      ),
    );
    const table = await openLibrary();

    await user.click(within(table).getByRole("button", { name: "Preview How DNS works" }));
    const dialog = await screen.findByRole("dialog", { name: "Preview of How DNS works" });
    const passages = await within(dialog).findByRole("list", { name: "Extracted passages" });
    expect(within(passages).getByText("DNS maps names to addresses.")).toBeInTheDocument();
    expect(within(passages).getByText(/instruction-like text/)).toBeInTheDocument();
    expect(within(dialog).getByText("Passages 1 to 2 of 12")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Previous" })).toBeDisabled();

    await user.click(within(dialog).getByRole("button", { name: "Next" }));

    expect(await within(dialog).findByText("Resolvers cache answers.")).toBeInTheDocument();
    expect(knowledgeApi.previewSource).toHaveBeenLastCalledWith(READY_ID, 5);
    expect(within(dialog).getByRole("button", { name: "Next" })).toBeDisabled();
    await user.click(within(dialog).getByRole("button", { name: "Previous" }));
    expect(await within(dialog).findByText("DNS maps names to addresses.")).toBeInTheDocument();
  });

  it("explains a preview that cannot be loaded", async () => {
    const user = userEvent.setup();
    knowledgeApi.previewSource.mockRejectedValue(problem("knowledge_source_not_ready", 409));
    const table = await openLibrary();

    await user.click(within(table).getByRole("button", { name: "Preview How DNS works" }));

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "This source is not ready yet. Try again when it has finished.",
    );
  });
});

describe("add a web page", () => {
  it("adds the trimmed https address and clears the field", async () => {
    const user = userEvent.setup();
    knowledgeApi.addUrlSource.mockResolvedValue(pendingSource);
    await openLibrary();
    const field = screen.getByRole("textbox", { name: "Web page address" });

    await user.type(field, "  https://example.com/new-page  ");
    await user.click(screen.getByRole("button", { name: "Add page" }));

    await waitFor(() => {
      expect(knowledgeApi.addUrlSource).toHaveBeenCalledExactlyOnceWith(
        "https://example.com/new-page",
      );
    });
    await waitFor(() => {
      expect(field).toHaveValue("");
    });
  });

  it("refuses an http address without calling the server", async () => {
    const user = userEvent.setup();
    await openLibrary();

    await user.type(
      screen.getByRole("textbox", { name: "Web page address" }),
      "http://example.com/page",
    );
    await user.click(screen.getByRole("button", { name: "Add page" }));

    expect(
      await screen.findByText(
        "Only https addresses can be added. Use the secure version of the page.",
      ),
    ).toBeVisible();
    expect(knowledgeApi.addUrlSource).not.toHaveBeenCalled();
  });

  it("asks for an address when the field is empty", async () => {
    const user = userEvent.setup();
    await openLibrary();

    await user.click(screen.getByRole("button", { name: "Add page" }));

    expect(await screen.findByText("Enter the address of a web page.")).toBeVisible();
  });

  it("shows the server's reason when the page is refused", async () => {
    const user = userEvent.setup();
    knowledgeApi.addUrlSource.mockRejectedValue(problem("knowledge_source_exists", 409));
    await openLibrary();

    await user.type(
      screen.getByRole("textbox", { name: "Web page address" }),
      "https://example.com/dns",
    );
    await user.click(screen.getByRole("button", { name: "Add page" }));

    const form = screen.getByRole("form", { name: "Add a web page" });
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "This page is already in your library.",
    );
  });
});

describe("upload a document", () => {
  const notes = () => new File(["# Notes"], "notes.md", { type: "text/markdown" });

  it("states the accepted formats and the size limit", async () => {
    await openLibrary();

    expect(
      await screen.findByText("PDF, DOCX, Markdown or plain text. Up to 1.0 MB each."),
    ).toBeVisible();
  });

  it("uploads a document and shows the progress while it is sent", async () => {
    const user = userEvent.setup();
    let finish: (value: typeof documentSource) => void = () => undefined;
    knowledgeApi.uploadDocumentSource.mockImplementation(
      (_input: object, onProgress: (percent: number) => void) =>
        new Promise((resolve) => {
          onProgress(40);
          finish = resolve;
        }),
    );
    await openLibrary();
    await screen.findByText(/Up to 1\.0 MB each/);
    const file = notes();

    await user.upload(screen.getByLabelText("Document"), file);
    await user.type(screen.getByRole("textbox", { name: "Title (optional)" }), "My notes");
    await user.click(screen.getByRole("button", { name: "Upload document" }));

    const progress = await screen.findByRole("progressbar", { name: "Uploading" });
    expect(progress).toHaveAttribute("value", "40");
    expect(screen.getByText("40%")).toBeVisible();
    expect(screen.getByRole("button", { name: "Upload document" })).toBeDisabled();
    finish(documentSource);
    await waitFor(() => {
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    });
    expect(knowledgeApi.uploadDocumentSource.mock.calls[0]?.[0]).toEqual({
      file,
      title: "My notes",
    });
  });

  it("refuses an unsupported type without calling the server", async () => {
    const user = userEvent.setup({ applyAccept: false });
    await openLibrary();

    await user.upload(
      screen.getByLabelText("Document"),
      new File(["<p>hi</p>"], "page.html", { type: "text/html" }),
    );
    await user.click(screen.getByRole("button", { name: "Upload document" }));

    expect(
      await screen.findByText(
        "This file type is not supported. Choose PDF, DOCX, Markdown or plain text.",
      ),
    ).toBeVisible();
    expect(knowledgeApi.uploadDocumentSource).not.toHaveBeenCalled();
  });

  it("refuses a file over the limit from the public setting", async () => {
    const user = userEvent.setup();
    await openLibrary();
    await screen.findByText(/Up to 1\.0 MB each/);
    const large = new File([new Uint8Array(2 * 1024 * 1024)], "huge.pdf", {
      type: "application/pdf",
    });

    await user.upload(screen.getByLabelText("Document"), large);
    await user.click(screen.getByRole("button", { name: "Upload document" }));

    expect(await screen.findByText("This file is 2.0 MB. The limit is 1.0 MB.")).toBeVisible();
    expect(knowledgeApi.uploadDocumentSource).not.toHaveBeenCalled();
  });

  it("asks for a file when none is chosen", async () => {
    const user = userEvent.setup();
    await openLibrary();

    await user.click(screen.getByRole("button", { name: "Upload document" }));

    expect(await screen.findByText("Choose a document to upload.")).toBeVisible();
  });

  it("shows the server's reason when the upload is refused", async () => {
    const user = userEvent.setup();
    knowledgeApi.uploadDocumentSource.mockRejectedValue(
      problem("knowledge_upload_unsupported", 422),
    );
    await openLibrary();

    await user.upload(screen.getByLabelText("Document"), notes());
    await user.click(screen.getByRole("button", { name: "Upload document" }));

    const form = screen.getByRole("form", { name: "Upload a document" });
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "This file is not a supported document.",
    );
  });
});

describe("polling while sources are being read", () => {
  const wrapper = (client: ReturnType<typeof makeTestQueryClient>) =>
    function Wrapper({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    };

  it("polls while a source is not finished and stops once every source is", async () => {
    vi.useFakeTimers();
    knowledgeApi.listSources
      .mockResolvedValueOnce(page(pendingSource))
      .mockResolvedValueOnce(page(source({ ...pendingSource, status: "ingesting" })))
      .mockResolvedValue(page(source({ ...pendingSource, status: "ready" })));
    const client = makeTestQueryClient();
    renderHook(() => useSources(), { wrapper: wrapper(client) });

    await vi.advanceTimersByTimeAsync(0);
    expect(knowledgeApi.listSources).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(SOURCE_POLL_INTERVAL_MS);
    expect(knowledgeApi.listSources).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(SOURCE_POLL_INTERVAL_MS);
    expect(knowledgeApi.listSources).toHaveBeenCalledTimes(3);

    await vi.advanceTimersByTimeAsync(SOURCE_POLL_INTERVAL_MS * 5);
    expect(knowledgeApi.listSources).toHaveBeenCalledTimes(3);
  });

  it("does not poll when every source has finished", async () => {
    vi.useFakeTimers();
    knowledgeApi.listSources.mockResolvedValue(page(source(), failedSource));
    const client = makeTestQueryClient();
    renderHook(() => useSources(), { wrapper: wrapper(client) });

    await vi.advanceTimersByTimeAsync(SOURCE_POLL_INTERVAL_MS * 4);

    expect(knowledgeApi.listSources).toHaveBeenCalledTimes(1);
  });
});
