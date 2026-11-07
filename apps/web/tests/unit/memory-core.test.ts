import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  approveMemory,
  clearMemories,
  createMemory,
  deleteMemory,
  listMemories,
  memorySummary,
  rejectMemory,
  updateMemory,
} from "@/features/memory/api/memory.api";
import { memoryErrorMessage, memoryGuidance } from "@/features/memory/errors";
import { memoryKeys } from "@/features/memory/query-keys";
import {
  effectiveMaxLength,
  memoryFormSchema,
  memoryLabel,
  parseKind,
  parseStatus,
} from "@/features/memory/schemas/memory.schema";
import { ApiError } from "@/lib/api/api-error";

import { memory, MEMORY_ID, summary } from "./memory-fixtures";

const client = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
}));

vi.mock("@/lib/api/client", () => ({ apiClient: client }));

const problem = (code: string, status: number, retryAfterSeconds: number | null = null) =>
  new ApiError({
    kind: "http",
    status,
    code,
    title: code,
    detail: null,
    retryAfterSeconds,
  });

beforeEach(() => {
  vi.clearAllMocks();
});

describe("memory api", () => {
  it("lists memories with the filters, the cursor and the page size", async () => {
    client.get.mockResolvedValue({ data: { items: [memory()], nextCursor: "next" } });

    const page = await listMemories({ status: "active", kind: "fact" }, "abc");

    expect(page.nextCursor).toBe("next");
    expect(client.get).toHaveBeenCalledExactlyOnceWith("/v1/memory", {
      authenticated: true,
      params: { status: "active", kind: "fact", cursor: "abc", limit: 20 },
    });
  });

  it("rejects a list response that breaks the contract", async () => {
    client.get.mockResolvedValue({ data: { items: [{ id: "nope" }] } });

    await expect(listMemories({})).rejects.toThrow();
  });

  it("reads the summary", async () => {
    client.get.mockResolvedValue({ data: summary() });

    await expect(memorySummary()).resolves.toEqual(summary());
    expect(client.get).toHaveBeenCalledExactlyOnceWith("/v1/memory/summary", {
      authenticated: true,
    });
  });

  it("creates a memory with its kind and text only", async () => {
    client.post.mockResolvedValue({ data: memory() });

    await createMemory({ kind: "fact", content: "Teaches nursing" });

    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      "/v1/memory",
      { kind: "fact", content: "Teaches nursing" },
      { authenticated: true },
    );
  });

  it("refuses to create a memory over 500 characters before calling the server", async () => {
    await expect(createMemory({ kind: "fact", content: "x".repeat(501) })).rejects.toThrow();

    expect(client.post).not.toHaveBeenCalled();
  });

  it("patches only the fields it is given", async () => {
    client.patch.mockResolvedValue({ data: memory() });

    await updateMemory(MEMORY_ID, { content: "New text" });

    expect(client.patch).toHaveBeenCalledExactlyOnceWith(
      `/v1/memory/${MEMORY_ID}`,
      { content: "New text" },
      { authenticated: true },
    );
  });

  it("rejects a path that is not a UUID", async () => {
    await expect(deleteMemory("../etc")).rejects.toThrow();

    expect(client.delete).not.toHaveBeenCalled();
  });

  it("deletes one memory", async () => {
    client.delete.mockResolvedValue({ data: undefined });

    await deleteMemory(MEMORY_ID);

    expect(client.delete).toHaveBeenCalledExactlyOnceWith(`/v1/memory/${MEMORY_ID}`, {
      authenticated: true,
    });
  });

  it("approves as is or with edited text", async () => {
    client.post.mockResolvedValue({ data: memory() });

    await approveMemory(MEMORY_ID);
    await approveMemory(MEMORY_ID, "Edited");

    expect(client.post).toHaveBeenNthCalledWith(
      1,
      `/v1/memory/${MEMORY_ID}/approve`,
      {},
      {
        authenticated: true,
      },
    );
    expect(client.post).toHaveBeenNthCalledWith(
      2,
      `/v1/memory/${MEMORY_ID}/approve`,
      { content: "Edited" },
      { authenticated: true },
    );
  });

  it("rejects a suggestion", async () => {
    client.post.mockResolvedValue({ data: memory({ status: "rejected" }) });

    await expect(rejectMemory(MEMORY_ID)).resolves.toMatchObject({ status: "rejected" });
    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      `/v1/memory/${MEMORY_ID}/reject`,
      undefined,
      { authenticated: true },
    );
  });

  it("clears every memory or only one status and returns the count", async () => {
    client.delete.mockResolvedValue({ data: { deleted: 4 } });

    await expect(clearMemories()).resolves.toEqual({ deleted: 4 });
    await clearMemories("rejected");

    expect(client.delete).toHaveBeenNthCalledWith(1, "/v1/memory", {
      authenticated: true,
      params: {},
    });
    expect(client.delete).toHaveBeenNthCalledWith(2, "/v1/memory", {
      authenticated: true,
      params: { status: "rejected" },
    });
  });
});

describe("memory schema", () => {
  const schema = memoryFormSchema(80);

  it("trims the text and requires at least one character", () => {
    expect(schema.safeParse({ kind: "fact", content: "  hello  " })).toMatchObject({
      success: true,
      data: { content: "hello" },
    });
    expect(schema.safeParse({ kind: "fact", content: "   " }).success).toBe(false);
  });

  it("enforces the length limit it was built with", () => {
    expect(schema.safeParse({ kind: "fact", content: "x".repeat(80) }).success).toBe(true);
    const result = schema.safeParse({ kind: "fact", content: "x".repeat(81) });
    expect(result.success).toBe(false);
    expect(result.error?.issues[0]?.message).toBe("Keep it to 80 characters or fewer.");
  });

  it("never allows more than the storage limit", () => {
    expect(effectiveMaxLength(undefined)).toBe(500);
    expect(effectiveMaxLength(300)).toBe(300);
    expect(effectiveMaxLength(900)).toBe(500);
  });

  it("parses filter values and shortens long labels", () => {
    expect(parseKind("fact")).toBe("fact");
    expect(parseKind("")).toBeUndefined();
    expect(parseStatus("rejected")).toBe("rejected");
    expect(parseStatus("other")).toBeUndefined();
    expect(memoryLabel("short")).toBe("short");
    expect(memoryLabel("y".repeat(100))).toBe(`${"y".repeat(48)}...`);
  });
});

describe("memory error mapping", () => {
  it("maps every documented problem code to guidance", () => {
    for (const code of [
      "memory_not_found",
      "memory_limit_reached",
      "memory_duplicate",
      "memory_not_proposed",
      "memory_not_editable",
      "memory_content_too_long",
      "memory_content_rejected",
      "content_blocked",
      "content_held",
      "safety_unavailable",
    ]) {
      expect(memoryGuidance[code]).toBeTruthy();
      expect(memoryErrorMessage(problem(code, 409))).toBe(memoryGuidance[code]);
    }
  });

  it("tells the user how long to wait when rate limited", () => {
    expect(memoryErrorMessage(problem("rate_limited", 429, 30))).toBe(
      "You are saving memories too quickly. Wait 30 seconds and try again.",
    );
  });

  it("falls back to the shared message for unknown codes", () => {
    expect(memoryErrorMessage(problem("surprise", 500))).toContain("Something went wrong");
  });
});

describe("memory query keys", () => {
  it("nests list and summary keys under the feature root", () => {
    expect(memoryKeys.list({ status: "active" }).slice(0, 2)).toEqual(["memory", "list"]);
    expect(memoryKeys.summary()).toEqual(["memory", "summary"]);
  });
});
