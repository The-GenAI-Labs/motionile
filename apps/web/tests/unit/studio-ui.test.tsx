import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ChatPanel } from "@/features/studio/components/chat-panel";
import { ExportDialog } from "@/features/studio/components/export-dialog";
import { ProjectList } from "@/features/studio/components/project-list";
import { StudioEditor } from "@/features/studio/components/studio-editor";
import {
  type EditorSession,
  EditorSessionContext,
} from "@/features/studio/hooks/use-editor-session";
import { normalizeDocument } from "@/features/studio/lib/document";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";
import type { ChatMessage, ExportStreamEvent } from "@/features/studio/types/studio.types";
import { ApiError } from "@/lib/api/api-error";

import { renderWithQuery } from "./render-with-query";
import {
  asset,
  ASSET_ID,
  CLIP_ID,
  EXPORT_ID,
  exportView,
  project,
  PROJECT_ID,
  publicSettings,
  revisionResult,
  summary,
  videoClip,
} from "./studio-fixtures";

const studioApi = vi.hoisted(() => ({
  listProjects: vi.fn(),
  createProject: vi.fn(),
  getProject: vi.fn(),
  renameProject: vi.fn(),
  deleteProject: vi.fn(),
  listRevisions: vi.fn(),
  createRevision: vi.fn(),
  undoRevision: vi.fn(),
  redoRevision: vi.fn(),
  restoreRevision: vi.fn(),
  listAssets: vi.fn(),
  importJob: vi.fn(),
  uploadAsset: vi.fn(),
  deleteAsset: vi.fn(),
  estimateExport: vi.fn(),
  createExport: vi.fn(),
  listExports: vi.fn(),
  getExport: vi.fn(),
  cancelExport: vi.fn(),
}));
const studioEvents = vi.hoisted(() => ({
  followAssets: vi.fn(),
  followExport: vi.fn(),
  runAgentTurn: vi.fn(),
}));
const platformApi = vi.hoisted(() => ({ publicSettings: vi.fn() }));
const authApi = vi.hoisted(() => ({ currentUser: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("@/features/studio/api/studio.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...studioApi,
}));
vi.mock("@/features/studio/api/studio-events.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...studioEvents,
}));
vi.mock("@/features/platform/api/platform.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...platformApi,
}));
vi.mock("@/features/auth/api/auth.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...authApi,
}));
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/studio",
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

const problem = (status: number, code: string) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

beforeEach(() => {
  vi.clearAllMocks();
  useStudioEditorStore.getState().reset();
  platformApi.publicSettings.mockResolvedValue(publicSettings());
  authApi.currentUser.mockResolvedValue({ id: "018f0000-0000-7000-8000-0000000000aa" });
  studioEvents.followAssets.mockImplementation(
    ({ signal }: { signal: AbortSignal }) =>
      new Promise((resolve) => {
        signal.addEventListener("abort", () => {
          resolve("aborted");
        });
      }),
  );
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the Studio project list", () => {
  it("leads an empty account into importing a video or uploading footage", async () => {
    const user = userEvent.setup();
    studioApi.listProjects.mockResolvedValue({ items: [], nextCursor: null });
    studioApi.createProject.mockResolvedValue(project());
    renderWithQuery(<ProjectList />);

    const empty = await screen.findByRole("region", { name: "No Studio projects yet" });
    await user.click(within(empty).getByRole("button", { name: "Upload footage" }));
    const dialog = screen.getByRole("dialog", { name: "New Studio project" });
    await user.type(within(dialog).getByRole("textbox", { name: "Project name" }), "Launch cut");
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Shape" }), "9:16");
    await user.click(within(dialog).getByRole("button", { name: "Create project" }));

    await waitFor(() => {
      expect(router.push).toHaveBeenCalledWith(`/studio/${PROJECT_ID}?start=upload`);
    });
    expect(studioApi.createProject).toHaveBeenCalledWith({
      name: "Launch cut",
      aspect: "9:16",
      fps: 30,
    });
  });

  it("shows a safety refusal of the project name inside the dialog", async () => {
    const user = userEvent.setup();
    studioApi.listProjects.mockResolvedValue({ items: [summary()], nextCursor: null });
    studioApi.createProject.mockRejectedValue(problem(422, "content_blocked"));
    renderWithQuery(<ProjectList />);

    await user.click(await screen.findByRole("button", { name: "New project" }));
    const dialog = screen.getByRole("dialog", { name: "New Studio project" });
    await user.type(within(dialog).getByRole("textbox", { name: "Project name" }), "Bad name");
    await user.click(within(dialog).getByRole("button", { name: "Create project" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("safety checks refused");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("lists projects and deletes one after confirmation", async () => {
    const user = userEvent.setup();
    studioApi.listProjects.mockResolvedValue({ items: [summary()], nextCursor: null });
    studioApi.deleteProject.mockResolvedValue(undefined);
    renderWithQuery(<ProjectList />);

    const list = await screen.findByRole("list", { name: "Studio projects" });
    expect(within(list).getByRole("link", { name: "Launch cut" })).toHaveAttribute(
      "href",
      `/studio/${PROJECT_ID}`,
    );
    await user.click(within(list).getByRole("button", { name: "Delete Launch cut" }));
    const confirm = screen.getByRole("alertdialog", { name: "Delete this project?" });
    await user.click(within(confirm).getByRole("button", { name: "Delete project" }));

    await waitFor(() => {
      expect(studioApi.deleteProject).toHaveBeenCalledWith(PROJECT_ID);
    });
  });

  it("says when Studio is switched off", async () => {
    platformApi.publicSettings.mockResolvedValue(publicSettings({ "studio.enabled": false }));
    studioApi.listProjects.mockResolvedValue({ items: [], nextCursor: null });
    renderWithQuery(<ProjectList />);

    expect(
      await screen.findByRole("region", { name: "Motionile Studio is switched off" }),
    ).toBeInTheDocument();
  });
});

const chatProps = {
  messages: [] as ChatMessage[],
  running: false,
  agentEnabled: true,
  turnCredits: 2,
  currentVersion: 4,
  undoPending: false,
  onSend: vi.fn().mockResolvedValue(undefined),
  onUndo: vi.fn(),
};

describe("the Studio assistant panel", () => {
  it("counts characters, sends with Enter and fills in suggestions", async () => {
    const user = userEvent.setup();
    const onSend = vi.fn().mockResolvedValue(undefined);
    renderWithQuery(<ChatPanel {...chatProps} onSend={onSend} />);

    expect(screen.getByText("2 credits per change")).toBeInTheDocument();
    const input = screen.getByRole("textbox", { name: "Message the assistant" });
    await user.type(input, "Add a title");
    expect(screen.getByText("11 of 2,000 characters")).toBeInTheDocument();
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(onSend).toHaveBeenCalledWith("Add a title");
    });
    await user.click(screen.getByRole("button", { name: "Add a title" }));
    expect(input).toHaveValue("Add a title: ");
    expect(input).toHaveFocus();
    await user.type(input, "Launch day{Enter}");
    await waitFor(() => {
      expect(onSend).toHaveBeenLastCalledWith("Add a title: Launch day");
    });
    expect(onSend).toHaveBeenCalledTimes(2);
  });

  it("shows the reply, the changes, the credits and undo only for the latest change", async () => {
    const user = userEvent.setup();
    const onUndo = vi.fn();
    const messages: ChatMessage[] = [
      { id: "u1", role: "user", text: "Make it 9:16", status: "done" },
      {
        id: "a1",
        role: "agent",
        text: "I changed the shape.",
        status: "done",
        summary: "Changed the shape to 9:16",
        steps: 1,
        creditsCharged: 2,
        revisionNumber: 4,
      },
      {
        id: "a2",
        role: "agent",
        text: "The assistant cannot carry out that request.",
        status: "failed",
        errorCode: "policy_prompt_injection",
      },
    ];
    renderWithQuery(<ChatPanel {...chatProps} messages={messages} onUndo={onUndo} />);

    const log = screen.getByRole("log", { name: "Conversation with the assistant" });
    expect(within(log).getByText("I changed the shape.")).toBeInTheDocument();
    expect(within(log).getByText("Changed the shape to 9:16")).toBeInTheDocument();
    expect(within(log).getByText("Charged 2 credits · 1 step")).toBeInTheDocument();
    expect(within(log).getByRole("alert")).toHaveTextContent("cannot carry out");
    await user.click(within(log).getByRole("button", { name: "Undo this change" }));
    expect(onUndo).toHaveBeenCalledOnce();
  });

  it("disables the assistant when it is switched off", () => {
    renderWithQuery(<ChatPanel {...chatProps} agentEnabled={false} />);

    expect(screen.getByRole("status")).toHaveTextContent("The assistant is switched off");
    expect(screen.getByRole("textbox", { name: "Message the assistant" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add captions" })).toBeDisabled();
  });
});

describe("the Studio editor", () => {
  const openEditor = async () => {
    studioApi.getProject.mockResolvedValue(
      project({ canUndo: true }, [videoClip(CLIP_ID, 0, 4_000)]),
    );
    renderWithQuery(<StudioEditor projectId={PROJECT_ID} startIntent={null} />);
    return screen.findByRole("heading", { level: 1, name: "Launch cut" });
  };

  it("lays out the assistant, media, preview, inspector and timeline", async () => {
    await openEditor();

    expect(screen.getByRole("complementary", { name: "Assistant" })).toBeInTheDocument();
    expect(screen.getByRole("separator", { name: "Resize the assistant panel" })).toHaveAttribute(
      "aria-valuenow",
      "25",
    );
    expect(screen.getByRole("region", { name: "Media" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Inspector" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Preview" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Timeline" })).toBeInTheDocument();
    expect(screen.getByText(/Up to 60 MB and 30 minutes per file/)).toBeInTheDocument();
  });

  it("adds media to the timeline, splits at the playhead and saves both as one revision", async () => {
    const user = userEvent.setup();
    studioApi.createRevision.mockImplementation(() =>
      Promise.resolve(revisionResult(project({ version: 2 }), [])),
    );
    await openEditor();
    await screen.findByRole("region", { name: "Timeline" });

    await user.click(screen.getByRole("button", { name: "Add Beach footage.mp4 to the timeline" }));
    const clips = await screen.findAllByRole("button", { name: /video clip on Video 1/ });
    expect(clips).toHaveLength(2);
    act(() => {
      useStudioEditorStore.getState().setPlayhead(1_000);
    });
    await user.keyboard("{Control>}k{/Control}");

    await waitFor(() => {
      expect(studioApi.createRevision).toHaveBeenCalled();
    });
    const [, baseVersion, ops] = studioApi.createRevision.mock.calls[0] as [
      string,
      number,
      { op: string }[],
    ];
    expect(baseVersion).toBe(1);
    expect(ops.map((op) => op.op)).toEqual(["add_clip", "split_clip"]);
  });

  it("selects a clip with the keyboard, edits it in the inspector and undoes on the server", async () => {
    const user = userEvent.setup();
    studioApi.createRevision.mockResolvedValue(
      revisionResult(project({ version: 2, canUndo: true }), []),
    );
    studioApi.undoRevision.mockResolvedValue(revisionResult(project({ version: 3 }), []));
    await openEditor();

    const clip = await screen.findByRole("button", {
      name: /Beach footage\.mp4, video clip on Video 1/,
    });
    clip.focus();
    await user.keyboard("{Enter}");
    expect(clip).toHaveAttribute("aria-pressed", "true");
    const settings = screen.getByRole("form", { name: "Clip settings" });
    const volume = within(settings).getByRole("spinbutton", { name: "Volume (%)" });
    await user.clear(volume);
    await user.type(volume, "50");
    await user.tab();

    await waitFor(() => {
      expect(studioApi.createRevision).toHaveBeenCalled();
    });
    const [, , ops] = studioApi.createRevision.mock.calls[0] as [string, number, unknown[]];
    expect(ops).toEqual([{ op: "set_clip_properties", clipId: CLIP_ID, volume: 0.5 }]);

    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => {
      expect(studioApi.undoRevision).toHaveBeenCalledWith(PROJECT_ID, 2);
    });
  });

  it("opens the keyboard shortcut help with the question mark", async () => {
    const user = userEvent.setup();
    await openEditor();

    await user.keyboard("?");

    expect(await screen.findByRole("dialog", { name: "Keyboard shortcuts" })).toBeInTheDocument();
  });

  it("explains why media that clips use cannot be deleted", async () => {
    const user = userEvent.setup();
    studioApi.deleteAsset.mockRejectedValue(problem(409, "studio_asset_in_use"));
    await openEditor();

    await user.click(screen.getByRole("button", { name: "Delete Beach footage.mp4" }));
    const confirm = screen.getByRole("alertdialog", { name: "Delete this media?" });
    await user.click(within(confirm).getByRole("button", { name: "Delete media" }));

    expect(await within(confirm).findByRole("alert")).toHaveTextContent(
      "This media is used by clips on the timeline. Delete those clips first",
    );
    expect(studioApi.deleteAsset).toHaveBeenCalledWith(PROJECT_ID, ASSET_ID);
  });
});

const exportSession = (): EditorSession => {
  const value = project({ version: 2 }, [videoClip(CLIP_ID, 0, 4_000)]);
  return {
    projectId: PROJECT_ID,
    project: value,
    document: normalizeDocument(value.document),
    version: 2,
    status: "idle",
    assets: [asset()],
    assetConnection: "live",
    catalog: new Map(),
    edit: vi.fn(),
    flush: vi.fn().mockResolvedValue(undefined),
    adopt: vi.fn(),
    versionNow: () => 2,
  };
};

describe("the Studio export dialog", () => {
  it("shows the price, retries with the same idempotency key and follows the export", async () => {
    const user = userEvent.setup();
    studioApi.estimateExport.mockResolvedValue({
      credits: 5,
      durationMs: 4_000,
      resolution: "1080p",
      width: 1920,
      height: 1080,
    });
    studioApi.listExports.mockResolvedValue({ items: [], nextCursor: null });
    studioApi.createExport
      .mockRejectedValueOnce(ApiError.ofKind("network"))
      .mockResolvedValueOnce(exportView());
    studioApi.getExport.mockResolvedValue(exportView());
    studioEvents.followExport.mockImplementation(
      (
        _: string,
        handlers: { onEvent: (event: ExportStreamEvent) => void; onState: (state: string) => void },
      ) => {
        handlers.onState("live");
        handlers.onEvent({
          type: "progress",
          view: exportView({ status: "encoding", progress: 40 }),
        });
        handlers.onEvent({
          type: "progress",
          view: exportView({
            status: "completed",
            progress: 100,
            creditsCharged: 5,
            contentCredentials: { status: "verified", trust: "trusted" },
            videoUrl: "https://media.motionile.test/export.mp4?sig=1",
            deliveredAt: "2026-11-17T10:05:00Z",
          }),
        });
        return Promise.resolve("finished");
      },
    );
    renderWithQuery(
      <EditorSessionContext value={exportSession()}>
        <ExportDialog open onOpenChange={vi.fn()} />
      </EditorSessionContext>,
    );

    const submit = await screen.findByRole("button", { name: "Export for 5 credits" });
    await user.click(submit);
    expect(await screen.findByRole("alert")).toHaveTextContent("We could not reach the server");
    await user.click(screen.getByRole("button", { name: "Export for 5 credits" }));

    expect(await screen.findByRole("link", { name: "Download the video" })).toHaveAttribute(
      "href",
      "https://media.motionile.test/export.mp4?sig=1",
    );
    const keys = studioApi.createExport.mock.calls.map((call) => call[3] as string);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect(studioApi.createExport).toHaveBeenLastCalledWith(PROJECT_ID, "1080p", 2, keys[0]);
    expect(screen.getByRole("progressbar", { name: "Export progress" })).toHaveAttribute(
      "aria-valuenow",
      "100",
    );
    expect(screen.getByText(/Signed with Content Credentials/)).toBeInTheDocument();
    expect(studioEvents.followExport).toHaveBeenCalledWith(EXPORT_ID, expect.anything());
  });

  it("shows a completed export as finishing until it is delivered and hides cancel while saving", async () => {
    const user = userEvent.setup();
    studioApi.estimateExport.mockResolvedValue({
      credits: 5,
      durationMs: 4_000,
      resolution: "1080p",
      width: 1920,
      height: 1080,
    });
    studioApi.listExports.mockResolvedValue({ items: [], nextCursor: null });
    studioApi.createExport.mockResolvedValue(exportView());
    studioApi.getExport.mockResolvedValue(exportView());
    const emit: { current: ((event: ExportStreamEvent) => void) | null } = { current: null };
    studioEvents.followExport.mockImplementation(
      (_: string, handlers: { onEvent: (event: ExportStreamEvent) => void }) => {
        emit.current = handlers.onEvent;
        return new Promise(() => undefined);
      },
    );
    renderWithQuery(
      <EditorSessionContext value={exportSession()}>
        <ExportDialog open onOpenChange={vi.fn()} />
      </EditorSessionContext>,
    );

    await user.click(await screen.findByRole("button", { name: "Export for 5 credits" }));
    await waitFor(() => {
      expect(emit.current).not.toBeNull();
    });
    expect(screen.getByRole("button", { name: "Cancel export" })).toBeInTheDocument();
    act(() => {
      emit.current?.({ type: "progress", view: exportView({ status: "storing", progress: 95 }) });
    });
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Cancel export" })).not.toBeInTheDocument();
    });
    act(() => {
      emit.current?.({
        type: "progress",
        view: exportView({ status: "completed", progress: 100, creditsCharged: 5 }),
      });
    });
    await waitFor(() => {
      expect(screen.getByRole("progressbar", { name: "Export progress" })).toHaveAttribute(
        "aria-valuetext",
        "Finishing, 100 percent",
      );
    });
    expect(screen.getByText(/download appears in a moment/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Download the video" })).not.toBeInTheDocument();
    act(() => {
      emit.current?.({
        type: "progress",
        view: exportView({
          status: "completed",
          progress: 100,
          creditsCharged: 5,
          deliveredAt: "2026-11-17T10:05:00Z",
          videoUrl: "https://media.motionile.test/export.mp4?sig=2",
        }),
      });
    });
    expect(await screen.findByRole("link", { name: "Download the video" })).toBeInTheDocument();
  });

  it("stops offering cancel once the server says the export can no longer be cancelled", async () => {
    const user = userEvent.setup();
    studioApi.estimateExport.mockResolvedValue({
      credits: 5,
      durationMs: 4_000,
      resolution: "1080p",
      width: 1920,
      height: 1080,
    });
    studioApi.listExports.mockResolvedValue({ items: [], nextCursor: null });
    studioApi.createExport.mockResolvedValue(exportView({ status: "signing", progress: 80 }));
    studioApi.getExport.mockResolvedValue(exportView({ status: "signing", progress: 80 }));
    studioApi.cancelExport.mockRejectedValue(problem(409, "studio_export_not_cancellable"));
    studioEvents.followExport.mockImplementation(() => new Promise(() => undefined));
    renderWithQuery(
      <EditorSessionContext value={exportSession()}>
        <ExportDialog open onOpenChange={vi.fn()} />
      </EditorSessionContext>,
    );

    await user.click(await screen.findByRole("button", { name: "Export for 5 credits" }));
    await user.click(await screen.findByRole("button", { name: "Cancel export" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("can no longer be cancelled");
    expect(screen.queryByRole("button", { name: "Cancel export" })).not.toBeInTheDocument();
  });
});

describe("the Studio media bin", () => {
  it("explains a used-up transcription allowance and the daily media limit without an error", async () => {
    platformApi.publicSettings.mockResolvedValue(
      publicSettings({
        "studio.max_assets_per_user_per_day": 100,
        "studio.transcript_daily_seconds_per_user": 3_600,
      }),
    );
    studioApi.getProject.mockResolvedValue(
      project({ assets: [asset({ transcript: "limit_reached" })] }),
    );
    renderWithQuery(<StudioEditor projectId={PROJECT_ID} startIntent={null} />);

    const media = await screen.findByRole("list", { name: "Project media" });
    expect(
      await within(media).findByText(/allowance of 60 minutes is used up/),
    ).toBeInTheDocument();
    expect(within(media).queryByRole("alert")).not.toBeInTheDocument();
    expect(
      await screen.findByText(/You can add 100 media items a day, uploads and imports together/),
    ).toBeInTheDocument();
  });

  it("names the daily media limit when an upload is refused", async () => {
    const user = userEvent.setup();
    studioApi.getProject.mockResolvedValue(project());
    studioApi.uploadAsset.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 409,
        code: "studio_daily_asset_limit_reached",
        title: "Limit",
        detail: null,
        extensions: { limit: 100 },
      }),
    );
    renderWithQuery(<StudioEditor projectId={PROJECT_ID} startIntent={null} />);

    const form = await screen.findByRole("form", { name: "Upload footage" });
    await user.upload(
      within(form).getByLabelText("Upload footage"),
      new File(["video"], "clip.mp4", { type: "video/mp4" }),
    );

    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "You can add up to 100 media items a day",
    );
  });
});
