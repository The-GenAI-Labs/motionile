import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  addUrlSource,
  deleteSource,
  listSources,
  previewSource,
  refreshSource,
  uploadDocumentSource,
} from "@/features/knowledge/api/knowledge.api";
import {
  knowledgeErrorMessage,
  knowledgeFailureGuidance,
  knowledgeGuidance,
  sourceFailureMessage,
} from "@/features/knowledge/errors";
import { knowledgeKeys } from "@/features/knowledge/query-keys";
import {
  fileProblem,
  formatByteSize,
  isSourceActive,
  sourceDisplayName,
  uploadFormSchema,
  urlFormSchema,
  urlProblem,
} from "@/features/knowledge/schemas/knowledge.schema";
import { ApiError } from "@/lib/api/api-error";

import {
  documentSource,
  failedSource,
  pendingSource,
  preview,
  READY_ID,
  source,
} from "./knowledge-fixtures";

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));

vi.mock("@/lib/api/client", () => ({ apiClient: client }));

const problem = (code: string, status: number, retryAfterSeconds: number | null = null) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null, retryAfterSeconds });

const file = (name: string, size = 10) => new File([new Uint8Array(size)], name);

beforeEach(() => {
  vi.clearAllMocks();
});

describe("knowledge api", () => {
  it("lists sources with the cursor and page size", async () => {
    client.get.mockResolvedValue({ data: { items: [source()], nextCursor: null } });

    const page = await listSources("abc");

    expect(page.items).toHaveLength(1);
    expect(client.get).toHaveBeenCalledExactlyOnceWith("/v1/knowledge/sources", {
      authenticated: true,
      params: { cursor: "abc", limit: 50 },
    });
  });

  it("rejects a response that breaks the contract", async () => {
    client.get.mockResolvedValue({ data: { items: [{ id: READY_ID, status: "exploded" }] } });

    await expect(listSources()).rejects.toThrow();
  });

  it("adds a URL source and refuses a too-short address before the request", async () => {
    client.post.mockResolvedValue({ data: pendingSource });

    await expect(addUrlSource("https://example.com/queued")).resolves.toMatchObject({
      status: "pending",
    });
    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      "/v1/knowledge/sources/urls",
      { url: "https://example.com/queued" },
      { authenticated: true },
    );
    await expect(addUrlSource("short")).rejects.toThrow();
  });

  it("uploads the file as multipart form data and reports progress as a percentage", async () => {
    client.post.mockImplementation(
      (_path: string, _body: FormData, config: { onUploadProgress: (e: object) => void }) => {
        config.onUploadProgress({ loaded: 25, total: 100 });
        config.onUploadProgress({ loaded: 100, total: 100 });
        config.onUploadProgress({ loaded: 5 });
        return Promise.resolve({ data: documentSource });
      },
    );
    const onProgress = vi.fn();
    const notes = file("notes.md", 4);

    await expect(
      uploadDocumentSource({ file: notes, title: "My notes" }, onProgress),
    ).resolves.toMatchObject({ kind: "document" });

    const [path, body, config] = client.post.mock.calls[0] as [string, FormData, object];
    expect(path).toBe("/v1/knowledge/sources/uploads");
    expect(body.get("file")).toBe(notes);
    expect(body.get("title")).toBe("My notes");
    expect(config).toMatchObject({
      authenticated: true,
      headers: { "Content-Type": "multipart/form-data" },
    });
    expect(onProgress.mock.calls).toEqual([[25], [100]]);
  });

  it("omits an empty title from the upload", async () => {
    client.post.mockResolvedValue({ data: documentSource });

    await uploadDocumentSource({ file: file("notes.txt") });

    const [, body] = client.post.mock.calls[0] as [string, FormData];
    expect(body.has("title")).toBe(false);
  });

  it("pages the preview five passages at a time", async () => {
    client.get.mockResolvedValue({ data: preview() });

    await expect(previewSource(READY_ID, 5)).resolves.toMatchObject({ totalChunks: 12 });

    expect(client.get).toHaveBeenCalledExactlyOnceWith(
      `/v1/knowledge/sources/${READY_ID}/preview`,
      { authenticated: true, params: { offset: 5, limit: 5 } },
    );
  });

  it("refreshes and deletes by validated id", async () => {
    client.post.mockResolvedValue({ data: pendingSource });
    client.delete.mockResolvedValue({ data: undefined });

    await refreshSource(READY_ID);
    await deleteSource(READY_ID);

    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      `/v1/knowledge/sources/${READY_ID}/refresh`,
      undefined,
      { authenticated: true },
    );
    expect(client.delete).toHaveBeenCalledExactlyOnceWith(`/v1/knowledge/sources/${READY_ID}`, {
      authenticated: true,
    });
    await expect(deleteSource("not-an-id")).rejects.toThrow();
  });
});

describe("url validation", () => {
  it("accepts https addresses and trims them", () => {
    const parsed = urlFormSchema(false).safeParse({ url: "  https://example.com/a?b=1  " });

    expect(parsed).toMatchObject({ success: true, data: { url: "https://example.com/a?b=1" } });
  });

  it.each([
    ["", "Enter the address of a web page."],
    ["example.com/page", "Enter a full web address, for example https://example.com/article."],
    [
      "http://example.com/page",
      "Only https addresses can be added. Use the secure version of the page.",
    ],
    ["ftp://example.com/file", "The address must start with https://."],
    ["https://user:secret@example.com/", "Remove the username and password from the address."],
  ])("explains why %j is refused", (url, message) => {
    const parsed = urlFormSchema(false).safeParse({ url });

    expect(parsed.success).toBe(false);
    expect(parsed.error?.issues[0]?.message).toBe(message);
  });

  it("allows plain http only for loopback hosts and only when permitted", () => {
    expect(urlProblem("http://127.0.0.1:8765/page", true)).toBeNull();
    expect(urlProblem("http://localhost:8765/page", true)).toBeNull();
    expect(urlProblem("http://127.0.0.1:8765/page", false)).not.toBeNull();
    expect(urlProblem("http://example.com/page", true)).not.toBeNull();
    expect(urlProblem("http://169.254.169.254/", true)).not.toBeNull();
  });

  it("limits the length of the address", () => {
    const url = `https://example.com/${"a".repeat(2048)}`;

    expect(urlFormSchema(false).safeParse({ url }).success).toBe(false);
  });
});

describe("document validation", () => {
  it("accepts the supported formats in any letter case", () => {
    for (const name of ["a.pdf", "b.DOCX", "c.md", "d.markdown", "e.txt"]) {
      expect(fileProblem(file(name), 1_000)).toBeNull();
    }
  });

  it("refuses other formats, empty files and files over the limit", () => {
    expect(fileProblem(file("page.html"), 1_000)).toBe(
      "This file type is not supported. Choose PDF, DOCX, Markdown or plain text.",
    );
    expect(fileProblem(file("empty.txt", 0), 1_000)).toBe("This file is empty.");
    expect(fileProblem(file("big.pdf", 3 * 1024 * 1024), 2 * 1024 * 1024)).toBe(
      "This file is 3.0 MB. The limit is 2.0 MB.",
    );
  });

  it("skips the size check when the limit is unknown", () => {
    expect(fileProblem(file("big.pdf", 3 * 1024 * 1024), null)).toBeNull();
  });

  it("requires a file in the form schema and bounds the title", () => {
    const schema = uploadFormSchema(1_000);

    expect(schema.safeParse({ title: "" }).error?.issues[0]?.message).toBe(
      "Choose a document to upload.",
    );
    expect(schema.safeParse({ file: file("a.txt"), title: "x".repeat(201) }).success).toBe(false);
    expect(schema.safeParse({ file: file("a.txt"), title: " Notes " })).toMatchObject({
      success: true,
      data: { title: "Notes" },
    });
  });

  it("formats sizes for display", () => {
    expect(formatByteSize(100)).toBe("1 KB");
    expect(formatByteSize(20_480)).toBe("20 KB");
    expect(formatByteSize(2_097_152)).toBe("2.0 MB");
  });
});

describe("source helpers", () => {
  it("names a source by title, then address, then a fallback", () => {
    expect(sourceDisplayName(source())).toBe("How DNS works");
    expect(sourceDisplayName(pendingSource)).toBe("https://example.com/queued");
    expect(sourceDisplayName(source({ title: null, uri: null }))).toBe("Untitled document");
  });

  it("treats pending and ingesting as not finished", () => {
    expect(isSourceActive(pendingSource)).toBe(true);
    expect(isSourceActive(source({ status: "ingesting" }))).toBe(true);
    expect(isSourceActive(source())).toBe(false);
    expect(isSourceActive(failedSource)).toBe(false);
  });
});

describe("knowledge error mapping", () => {
  it("maps every documented request problem code to guidance", () => {
    for (const code of [
      "knowledge_source_not_found",
      "knowledge_source_exists",
      "knowledge_source_limit_reached",
      "knowledge_source_busy",
      "knowledge_source_not_refreshable",
      "knowledge_source_not_ready",
      "knowledge_url_not_allowed",
      "knowledge_upload_too_large",
      "knowledge_upload_unsupported",
    ]) {
      expect(knowledgeErrorMessage(problem(code, 409))).toBe(knowledgeGuidance[code]);
    }
  });

  it("treats a 413 as an oversized upload and tells how long to wait when rate limited", () => {
    expect(knowledgeErrorMessage(problem("payload_too_large", 413))).toBe(
      knowledgeGuidance["knowledge_upload_too_large"],
    );
    expect(knowledgeErrorMessage(problem("rate_limited", 429, 90))).toBe(
      "You are adding sources too quickly. Wait 90 seconds and try again.",
    );
  });

  it("maps every documented failure code to text without internals", () => {
    for (const code of Object.keys(knowledgeFailureGuidance)) {
      expect(sourceFailureMessage(code, "stack trace at line 3")).toBe(
        knowledgeFailureGuidance[code],
      );
    }
    expect(Object.keys(knowledgeFailureGuidance)).toHaveLength(15);
  });

  it("names the existing source for duplicate content and uses a generic line for unknown codes", () => {
    expect(sourceFailureMessage("duplicate_content", "Same text as Lecture notes.pdf")).toBe(
      "Same text as Lecture notes.pdf",
    );
    expect(sourceFailureMessage("something_new", "internal detail")).toContain(
      "The source could not be read.",
    );
    expect(sourceFailureMessage(null, null)).toContain("The source could not be read.");
  });
});

describe("knowledge query keys", () => {
  it("keeps list and preview keys under the feature root", () => {
    expect(knowledgeKeys.sourceList().slice(0, 2)).toEqual(["knowledge", "sources"]);
    expect(knowledgeKeys.preview(READY_ID, 5)).toEqual(["knowledge", "preview", READY_ID, 5]);
  });
});
