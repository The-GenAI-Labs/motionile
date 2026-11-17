import { isSafetyRefusal } from "@/features/studio/errors";
import {
  type AssetCatalog,
  normalizeDocument,
  StudioOpError,
  type TimelineDocument,
} from "@/features/studio/lib/document";
import { assignedIds, remapIds } from "@/features/studio/lib/ids";
import { applyBatch, type PublicOp } from "@/features/studio/lib/ops";
import type { RevisionResult, StudioProject } from "@/features/studio/types/studio.types";
import { ApiError } from "@/lib/api/api-error";

export const MAX_OPS_PER_REVISION = 200;
export const DEFAULT_DEBOUNCE_MS = 400;
export const RETRY_DELAY_MS = 3_000;
export const MAX_SEND_ATTEMPTS = 3;
const MAX_SUMMARY_CHARS = 200;

export interface QueueTransport {
  send: (baseVersion: number, ops: PublicOp[], summary: string) => Promise<RevisionResult>;
  reload: () => Promise<StudioProject>;
}

export type QueueNotice =
  | { kind: "rejected"; code: string; detail: string | null; local: boolean }
  | { kind: "replayed" }
  | { kind: "discarded" }
  | { kind: "offline"; willRetry: boolean };

export type QueueStatus = "idle" | "pending" | "saving";

export interface QueueSnapshot {
  project: StudioProject;
  document: TimelineDocument;
  version: number;
  status: QueueStatus;
}

export interface QueueOptions {
  assets: AssetCatalog;
  debounceMs?: number;
  onNotice?: (notice: QueueNotice) => void;
  onConfirmed?: (project: StudioProject) => void;
  onIdsAssigned?: (mapping: ReadonlyMap<string, string>) => void;
}

export interface Edit {
  ops: PublicOp[];
  summary: string;
}

const OPERATION_CONFLICT_CODES: ReadonlySet<string> = new Set([
  "studio_track_locked",
  "studio_asset_not_found",
  "studio_transcript_unavailable",
]);

export const isVersionConflict = (error: ApiError): boolean =>
  error.status === 409 && error.code === "studio_version_conflict";

const isOperationRefusal = (error: ApiError): boolean =>
  error.status === 422 ||
  isSafetyRefusal(error.code) ||
  (error.status === 409 && OPERATION_CONFLICT_CODES.has(error.code));

const combinedSummary = (edits: readonly Edit[]): string => {
  const summaries = [...new Set(edits.map((edit) => edit.summary).filter((text) => text !== ""))];
  const joined = summaries.join("; ");
  return joined.length <= MAX_SUMMARY_CHARS ? joined : `${joined.slice(0, MAX_SUMMARY_CHARS - 1)}…`;
};

export const takeBatch = (edits: readonly Edit[]): [Edit[], Edit[]] => {
  const batch: Edit[] = [];
  let count = 0;
  for (const edit of edits) {
    if (batch.length > 0 && count + edit.ops.length > MAX_OPS_PER_REVISION) {
      break;
    }
    batch.push(edit);
    count += edit.ops.length;
  }
  return [batch, edits.slice(batch.length)];
};

export const replayEdits = (
  document: TimelineDocument,
  edits: readonly Edit[],
  assets: AssetCatalog,
): TimelineDocument | null => {
  try {
    return edits.reduce((current, edit) => applyBatch(current, edit.ops, assets), document);
  } catch (error) {
    if (error instanceof StudioOpError) {
      return null;
    }
    throw error;
  }
};

export class RevisionQueue {
  private confirmed: StudioProject;
  private document: TimelineDocument;
  private inflight: Edit[] | null = null;
  private pending: Edit[] = [];
  private snapshot: QueueSnapshot;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private attempts = 0;
  private disposed = false;
  private readonly listeners = new Set<() => void>();
  private idleWaiters: (() => void)[] = [];
  private readonly transport: QueueTransport;
  private readonly options: QueueOptions;
  private assets: AssetCatalog;

  constructor(project: StudioProject, transport: QueueTransport, options: QueueOptions) {
    this.confirmed = project;
    this.document = normalizeDocument(project.document);
    this.transport = transport;
    this.options = options;
    this.assets = options.assets;
    this.snapshot = this.buildSnapshot();
  }

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  readonly getSnapshot = (): QueueSnapshot => this.snapshot;

  setAssets(assets: AssetCatalog): void {
    this.assets = assets;
  }

  get busy(): boolean {
    return this.inflight !== null || this.pending.length > 0;
  }

  edit(ops: readonly PublicOp[], summary: string): boolean {
    if (ops.length === 0 || this.disposed) {
      return false;
    }
    let next: TimelineDocument;
    try {
      next = applyBatch(this.document, ops, this.assets);
    } catch (error) {
      if (error instanceof StudioOpError) {
        this.notify({ kind: "rejected", code: error.code, detail: error.message, local: true });
        return false;
      }
      throw error;
    }
    this.document = next;
    this.pending = [...this.pending, { ops: [...ops], summary }];
    this.publish();
    this.schedule(this.options.debounceMs ?? DEFAULT_DEBOUNCE_MS);
    return true;
  }

  adopt(project: StudioProject): void {
    if (this.disposed || project.version < this.confirmed.version) {
      return;
    }
    if (
      project.version === this.confirmed.version &&
      project.updatedAt === this.confirmed.updatedAt
    ) {
      if (project !== this.confirmed) {
        this.confirmed = project;
        this.publish();
      }
      return;
    }
    if (this.inflight !== null) {
      return;
    }
    this.rebase(project, this.pending);
  }

  flush(): Promise<void> {
    if (!this.busy) {
      return Promise.resolve();
    }
    const idle = new Promise<void>((resolve) => {
      this.idleWaiters.push(resolve);
    });
    this.clearTimer();
    void this.pump();
    return idle;
  }

  dispose(): void {
    this.disposed = true;
    this.clearTimer();
    this.listeners.clear();
    this.resolveIdle();
  }

  private isDisposed(): boolean {
    return this.disposed;
  }

  private rebase(project: StudioProject, edits: readonly Edit[]): boolean {
    this.confirmed = project;
    const base = normalizeDocument(project.document);
    const replayed = replayEdits(base, edits, this.assets);
    if (replayed === null) {
      this.pending = [];
      this.document = base;
      this.notify({ kind: "discarded" });
      this.publish();
      return false;
    }
    this.pending = [...edits];
    this.document = replayed;
    this.publish();
    return true;
  }

  private async pump(): Promise<void> {
    if (this.disposed || this.inflight !== null) {
      return;
    }
    if (this.pending.length === 0) {
      this.resolveIdle();
      return;
    }
    const [batch, rest] = takeBatch(this.pending);
    this.inflight = batch;
    this.pending = rest;
    this.publish();
    const ops = batch.flatMap((edit) => edit.ops);
    try {
      const result = await this.transport.send(this.confirmed.version, ops, combinedSummary(batch));
      if (this.isDisposed()) {
        return;
      }
      this.attempts = 0;
      this.inflight = null;
      const mapping = assignedIds(ops, result.ops);
      const remapped = this.pending.map((edit) => remapIds(edit, mapping));
      if (mapping.size > 0) {
        this.options.onIdsAssigned?.(mapping);
      }
      this.rebase(result.project, remapped);
      this.options.onConfirmed?.(result.project);
    } catch (error) {
      if (this.isDisposed()) {
        return;
      }
      await this.recover(batch, ApiError.from(error));
    }
    this.continue();
  }

  private async recover(batch: Edit[], error: ApiError): Promise<void> {
    if (isVersionConflict(error)) {
      this.attempts = 0;
      let fresh: StudioProject;
      try {
        fresh = await this.transport.reload();
      } catch {
        this.inflight = null;
        this.pending = [...batch, ...this.pending];
        this.notify({ kind: "offline", willRetry: true });
        this.publish();
        return;
      }
      if (this.isDisposed()) {
        return;
      }
      this.inflight = null;
      if (this.rebase(fresh, [...batch, ...this.pending])) {
        this.notify({ kind: "replayed" });
      }
      this.options.onConfirmed?.(fresh);
      return;
    }
    if (isOperationRefusal(error)) {
      this.attempts = 0;
      this.inflight = null;
      this.notify({ kind: "rejected", code: error.code, detail: error.detail, local: false });
      this.rebase(this.confirmed, this.pending);
      return;
    }
    this.attempts += 1;
    this.inflight = null;
    const willRetry = this.attempts < MAX_SEND_ATTEMPTS;
    this.notify({ kind: "offline", willRetry });
    if (willRetry) {
      this.pending = [...batch, ...this.pending];
      this.publish();
      return;
    }
    this.attempts = 0;
    this.rebase(this.confirmed, []);
  }

  private continue(): void {
    if (this.disposed) {
      return;
    }
    if (this.pending.length === 0) {
      this.resolveIdle();
      return;
    }
    this.schedule(this.attempts > 0 ? RETRY_DELAY_MS : 0);
  }

  private schedule(delayMs: number): void {
    this.clearTimer();
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.pump();
    }, delayMs);
  }

  private clearTimer(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
  }

  private resolveIdle(): void {
    const waiters = this.idleWaiters;
    this.idleWaiters = [];
    for (const resolve of waiters) {
      resolve();
    }
  }

  private notify(notice: QueueNotice): void {
    this.options.onNotice?.(notice);
  }

  private buildSnapshot(): QueueSnapshot {
    let status: QueueStatus = "idle";
    if (this.inflight !== null) {
      status = "saving";
    } else if (this.pending.length > 0) {
      status = "pending";
    }
    return {
      project: this.confirmed,
      document: this.document,
      version: this.confirmed.version,
      status,
    };
  }

  private publish(): void {
    this.snapshot = this.buildSnapshot();
    for (const listener of this.listeners) {
      listener();
    }
  }
}
