import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MemorySettings } from "@/features/memory/components/memory-settings";
import { ApiError } from "@/lib/api/api-error";

import {
  memory,
  MEMORY_ID,
  preferences,
  PROPOSED_ID,
  proposedMemory,
  rejectedMemory,
  summary,
} from "./memory-fixtures";
import { renderWithQuery } from "./render-with-query";

const memoryApi = vi.hoisted(() => ({
  listMemories: vi.fn(),
  memorySummary: vi.fn(),
  createMemory: vi.fn(),
  updateMemory: vi.fn(),
  deleteMemory: vi.fn(),
  approveMemory: vi.fn(),
  rejectMemory: vi.fn(),
  clearMemories: vi.fn(),
}));
const usersApi = vi.hoisted(() => ({
  userPreferences: vi.fn(),
  updateUserPreferences: vi.fn(),
}));

vi.mock("@/features/memory/api/memory.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...memoryApi,
}));
vi.mock("@/features/users/api/users.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...usersApi,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

const emptyPage = { items: [], nextCursor: null };

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(560);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
  memoryApi.memorySummary.mockResolvedValue(summary());
  memoryApi.listMemories.mockImplementation((filters: { status?: string }) => {
    if (filters.status === "proposed")
      return Promise.resolve({ items: [proposedMemory], nextCursor: null });
    if (filters.status === "rejected")
      return Promise.resolve({ items: [rejectedMemory], nextCursor: null });
    return Promise.resolve({ items: [memory()], nextCursor: null });
  });
  usersApi.userPreferences.mockResolvedValue(preferences());
  usersApi.updateUserPreferences.mockImplementation((input: object) =>
    Promise.resolve({ ...preferences(), ...input }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

const openPage = async () => {
  renderWithQuery(<MemorySettings />);
  await screen.findByRole("table", { name: "Memories" });
  return {
    suggestions: await screen.findByRole("table", { name: "Memory suggestions" }),
    memories: screen.getByRole("table", { name: "Memories" }),
  };
};

describe("memory settings", () => {
  it("shows the switch, the counts, the inbox and the list, and says only approved memories are used", async () => {
    const { suggestions, memories } = await openPage();

    expect(screen.getByRole("switch", { name: "Use memory in my videos" })).toBeChecked();
    expect(screen.getByText(/Only memories you approve are ever used\./)).toBeInTheDocument();
    const counts = screen.getByRole("region", { name: "Memory summary" });
    expect(within(counts).getByText("Waiting for approval").nextSibling).toHaveTextContent("1");
    expect(within(counts).getByText("Rejected").nextSibling).toHaveTextContent("2");
    expect(within(counts).getByText(/You are using 4 of 500 memories/)).toBeInTheDocument();
    expect(
      within(suggestions).getByText("Teaches first-year computer science students"),
    ).toBeInTheDocument();
    expect(
      within(memories).getByText("Prefers short sentences and concrete examples"),
    ).toBeInTheDocument();
  });

  it("turns memory off with the complete preferences update so the default voice is kept", async () => {
    const user = userEvent.setup();
    await openPage();

    await user.click(screen.getByRole("switch", { name: "Use memory in my videos" }));

    await waitFor(() => {
      expect(usersApi.updateUserPreferences).toHaveBeenCalledOnce();
    });
    expect(usersApi.updateUserPreferences.mock.calls[0]?.[0]).toEqual({
      defaultStyle: "clean-whiteboard",
      pace: "normal",
      language: "en",
      depth: "standard",
      defaultAspect: "16:9",
      captionsEnabled: true,
      defaultVoiceId: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9c01",
      webSearchDefault: "auto",
      memoryEnabled: false,
    });
    expect(memoryApi.memorySummary).toHaveBeenCalledTimes(2);
  });

  it("approves a suggestion as written", async () => {
    const user = userEvent.setup();
    const { suggestions } = await openPage();

    await user.click(
      within(suggestions).getByRole("button", {
        name: "Approve memory: Teaches first-year computer science students",
      }),
    );

    await waitFor(() => {
      expect(memoryApi.approveMemory).toHaveBeenCalledExactlyOnceWith(PROPOSED_ID, undefined);
    });
  });

  it("approves a suggestion after editing its text", async () => {
    const user = userEvent.setup();
    const { suggestions } = await openPage();

    await user.click(
      within(suggestions).getByRole("button", {
        name: "Edit and approve: Teaches first-year computer science students",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Edit and approve" });
    const text = within(dialog).getByRole("textbox", { name: "Memory" });
    await user.clear(text);
    await user.type(text, "Teaches second-year students");
    await user.click(within(dialog).getByRole("button", { name: "Approve memory" }));

    await waitFor(() => {
      expect(memoryApi.approveMemory).toHaveBeenCalledExactlyOnceWith(
        PROPOSED_ID,
        "Teaches second-year students",
      );
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("rejects a suggestion", async () => {
    const user = userEvent.setup();
    const { suggestions } = await openPage();

    await user.click(
      within(suggestions).getByRole("button", {
        name: "Reject memory: Teaches first-year computer science students",
      }),
    );

    await waitFor(() => {
      expect(memoryApi.rejectMemory).toHaveBeenCalledExactlyOnceWith(PROPOSED_ID);
    });
  });

  it("adds a memory and counts the characters against the maximum", async () => {
    const user = userEvent.setup();
    await openPage();

    await user.click(screen.getByRole("button", { name: "Add memory" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a memory" });
    expect(within(dialog).getByText("0 / 500 characters")).toBeInTheDocument();
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Type" }), "Fact");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Memory" }),
      "My audience is nurses",
    );
    expect(within(dialog).getByText("21 / 500 characters")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Save memory" }));

    await waitFor(() => {
      expect(memoryApi.createMemory).toHaveBeenCalledExactlyOnceWith({
        kind: "fact",
        content: "My audience is nurses",
      });
    });
  });

  it("uses the smaller maximum the server reports and explains a text that is too long", async () => {
    const user = userEvent.setup();
    memoryApi.memorySummary.mockResolvedValue(summary({ maxLength: 20 }));
    await openPage();

    await user.click(screen.getByRole("button", { name: "Add memory" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a memory" });
    await waitFor(() => {
      expect(within(dialog).getByText("0 / 20 characters")).toBeInTheDocument();
    });
    await user.type(
      within(dialog).getByRole("textbox", { name: "Memory" }),
      "This sentence is far too long",
    );
    await user.click(within(dialog).getByRole("button", { name: "Save memory" }));

    expect(
      await within(dialog).findByText("Keep it to 20 characters or fewer."),
    ).toBeInTheDocument();
    expect(memoryApi.createMemory).not.toHaveBeenCalled();
  });

  it("shows the server's reason when a memory is refused", async () => {
    const user = userEvent.setup();
    memoryApi.createMemory.mockRejectedValue(problem("memory_content_rejected", 422));
    await openPage();

    await user.click(screen.getByRole("button", { name: "Add memory" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a memory" });
    await user.type(within(dialog).getByRole("textbox", { name: "Memory" }), "call me on 99999");
    await user.click(within(dialog).getByRole("button", { name: "Save memory" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "This text cannot be saved as a memory.",
    );
  });

  it("edits an active memory and sends only what changed", async () => {
    const user = userEvent.setup();
    const { memories } = await openPage();

    await user.click(
      within(memories).getByRole("button", {
        name: "Edit memory: Prefers short sentences and concrete examples",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Edit memory" });
    const text = within(dialog).getByRole("textbox", { name: "Memory" });
    await user.clear(text);
    await user.type(text, "Prefers long explanations");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(memoryApi.updateMemory).toHaveBeenCalledExactlyOnceWith(MEMORY_ID, {
        content: "Prefers long explanations",
      });
    });
  });

  it("deletes a memory only after confirmation", async () => {
    const user = userEvent.setup();
    const { memories } = await openPage();

    await user.click(
      within(memories).getByRole("button", {
        name: "Delete memory: Prefers short sentences and concrete examples",
      }),
    );
    const dialog = await screen.findByRole("alertdialog", { name: "Delete this memory?" });
    expect(memoryApi.deleteMemory).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Delete memory" }));

    await waitFor(() => {
      expect(memoryApi.deleteMemory).toHaveBeenCalledExactlyOnceWith(MEMORY_ID);
    });
  });

  it("clears every memory only after confirmation", async () => {
    const user = userEvent.setup();
    memoryApi.clearMemories.mockResolvedValue({ deleted: 6 });
    await openPage();

    await user.click(screen.getByRole("button", { name: "Clear all" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Clear all memories?" });
    expect(memoryApi.clearMemories).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Clear all memories" }));

    await waitFor(() => {
      expect(memoryApi.clearMemories).toHaveBeenCalledExactlyOnceWith(undefined);
    });
  });

  it("filters by status and type and offers no edit for rejected memories", async () => {
    const user = userEvent.setup();
    await openPage();

    await user.selectOptions(screen.getByRole("combobox", { name: "Status" }), "Rejected");

    const memories = await screen.findByRole("table", { name: "Memories" });
    await within(memories).findByText("Is preparing a conference talk in March");
    expect(memoryApi.listMemories).toHaveBeenCalledWith({ status: "rejected" }, undefined);
    expect(
      within(memories).queryByRole("button", { name: /^Edit memory:/ }),
    ).not.toBeInTheDocument();
    expect(
      within(memories).getByRole("button", {
        name: "Delete memory: Is preparing a conference talk in March",
      }),
    ).toBeInTheDocument();

    await user.selectOptions(screen.getByRole("combobox", { name: "Type" }), "Fact");

    await waitFor(() => {
      expect(memoryApi.listMemories).toHaveBeenCalledWith(
        { status: "rejected", kind: "fact" },
        undefined,
      );
    });
  });

  it("shows empty states for the inbox and the list", async () => {
    memoryApi.listMemories.mockResolvedValue(emptyPage);
    renderWithQuery(<MemorySettings />);

    expect(await screen.findByRole("region", { name: "No suggestions waiting" })).toBeVisible();
    expect(await screen.findByRole("region", { name: "No memories yet" })).toBeVisible();
  });

  it("maps a failed list to guidance and retries", async () => {
    const user = userEvent.setup();
    memoryApi.listMemories.mockImplementation((filters: { status?: string }) =>
      filters.status === "proposed"
        ? Promise.resolve(emptyPage)
        : Promise.reject(problem("invalid_cursor", 422)),
    );
    renderWithQuery(<MemorySettings />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The list changed while you were reading it. Reload it.");
    memoryApi.listMemories.mockResolvedValue(emptyPage);
    await user.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("region", { name: "No memories yet" })).toBeVisible();
  });

  it("explains why the switch failed to save", async () => {
    const user = userEvent.setup();
    usersApi.updateUserPreferences.mockRejectedValue(problem("forbidden", 403));
    await openPage();

    await user.click(screen.getByRole("switch", { name: "Use memory in my videos" }));

    expect(await screen.findByText("Your account is not allowed to do this.")).toBeVisible();
  });
});
