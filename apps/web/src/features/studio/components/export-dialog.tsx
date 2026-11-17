"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Download, Loader2Icon, ShieldCheck, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { failureCodeMessage, studioErrorMessage } from "@/features/studio/errors";
import { useEditorSession } from "@/features/studio/hooks/use-editor-session";
import {
  useCancelExport,
  useCreateExport,
  useExportEstimate,
  useExportLive,
  useExports,
} from "@/features/studio/hooks/use-studio-export";
import { documentDurationMs, isMissing } from "@/features/studio/lib/document";
import { formatDuration } from "@/features/studio/lib/timecode";
import {
  exportFormSchema,
  type ExportFormValues,
  exportStatusLabel,
  isExportActive,
  isExportCancellable,
  isExportFinishing,
  RESOLUTION_OPTIONS,
} from "@/features/studio/schemas/studio.schema";
import type { StudioExport } from "@/features/studio/types/studio.types";
import { ApiError } from "@/lib/api/api-error";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatCredits, formatDateTime } from "@/lib/utils/format";

const resolutionLabels = {
  "720p": "720p, smaller file",
  "1080p": "1080p, full quality",
} as const satisfies Record<(typeof RESOLUTION_OPTIONS)[number], string>;

const credentialsText = (view: StudioExport): string => {
  if (view.contentCredentials.status === "verified") {
    return "Signed with Content Credentials that record it was edited in Motionile Studio with AI assistance.";
  }
  if (view.contentCredentials.status === "failed") {
    return "The Content Credentials could not be verified.";
  }
  return "This export has no Content Credentials.";
};

function ExportProgress({ exportId, onDone }: { exportId: string; onDone: () => void }) {
  const live = useExportLive(exportId);
  const cancel = useCancelExport();
  const [failure, setFailure] = useState<string | null>(null);
  const [cancelRefused, setCancelRefused] = useState(false);
  const view = live.view;
  if (view === undefined) {
    return <p className="text-sm text-muted-foreground">Starting the export</p>;
  }
  const active = isExportActive(view);
  const cancellable = isExportCancellable(view) && !cancelRefused;
  const label = exportStatusLabel(view);
  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <div className="flex items-center justify-between text-sm">
          <span>{label}</span>
          <span className="font-mono text-xs">{`${view.progress.toString()}%`}</span>
        </div>
        <div
          role="progressbar"
          aria-label="Export progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={view.progress}
          aria-valuetext={`${label}, ${view.progress.toString()} percent`}
          className="h-2 overflow-hidden rounded-full bg-elevated"
        >
          <div
            className="h-full bg-primary transition-[width] motion-reduce:transition-none"
            style={{ width: `${view.progress.toString()}%` }}
          />
        </div>
        <p aria-live="polite" className="sr-only">
          {`${label}, ${view.progress.toString()} percent`}
        </p>
      </div>
      {live.connection === "polling" ? (
        <p role="status" className="text-xs text-muted-foreground">
          Live updates are unavailable, so the progress is checked every few seconds.
        </p>
      ) : null}
      {isExportFinishing(view) || (view.status === "completed" && isMissing(view.videoUrl)) ? (
        <p role="status" className="text-sm text-muted-foreground">
          The video is encoded and signed. Motionile is saving it; the download appears in a moment.
        </p>
      ) : null}
      {view.status === "completed" && !isMissing(view.videoUrl) ? (
        <div className="space-y-2 rounded-md border p-3">
          <p className="flex items-start gap-2 text-sm">
            <ShieldCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            {credentialsText(view)}
          </p>
          <p className="font-mono text-xs text-muted-foreground">
            {`${view.width.toString()} × ${view.height.toString()} · ${formatDuration(view.durationMs)} · charged ${formatCredits(view.creditsCharged ?? 0)} credits`}
          </p>
          <Button asChild>
            <a href={view.videoUrl} download rel="noopener noreferrer">
              <Download aria-hidden="true" />
              Download the video
            </a>
          </Button>
        </div>
      ) : null}
      {view.status === "failed" ? (
        <p role="alert" className="text-sm text-destructive">
          {failureCodeMessage(
            view.errorCode,
            `${view.errorMessage ?? "The export failed."} Your credits were returned.`,
          )}
        </p>
      ) : null}
      {view.status === "cancelled" ? (
        <p className="text-sm text-muted-foreground">
          The export was cancelled and your credits were returned.
        </p>
      ) : null}
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      <div className="flex justify-end gap-2">
        {active && cancellable ? (
          <Button
            variant="outline"
            disabled={cancel.isPending}
            onClick={() => {
              setFailure(null);
              cancel.mutate(view.id, {
                onError: (error) => {
                  const normalized = ApiError.from(error);
                  if (normalized.code === "studio_export_not_cancellable") {
                    setCancelRefused(true);
                    live.refresh();
                  }
                  setFailure(studioErrorMessage(normalized));
                },
              });
            }}
          >
            <X aria-hidden="true" />
            Cancel export
          </Button>
        ) : null}
        {active ? null : (
          <Button variant="outline" onClick={onDone}>
            Start another export
          </Button>
        )}
      </div>
    </div>
  );
}

function PastExports({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const exports = useExports(projectId, enabled);
  const items = flattenCursorPages(exports.data?.pages);
  if (items.length === 0) {
    return null;
  }
  return (
    <section aria-labelledby="past-exports-heading" className="space-y-2 border-t pt-3">
      <h3 id="past-exports-heading" className="text-sm font-medium">
        Past exports
      </h3>
      <ul className="max-h-48 space-y-1 overflow-y-auto">
        {items.map((item) => (
          <li key={item.id} className="flex items-center justify-between gap-2 text-sm">
            <span className="min-w-0">
              <span className="font-mono text-xs">{item.resolution}</span>
              {` · ${formatDateTime(item.createdAt)}`}
            </span>
            <span className="flex items-center gap-2">
              <Badge variant={item.status === "failed" ? "destructive" : "outline"}>
                {exportStatusLabel(item)}
              </Badge>
              {item.status === "completed" && !isMissing(item.videoUrl) ? (
                <a
                  href={item.videoUrl}
                  download
                  rel="noopener noreferrer"
                  className="rounded-sm text-xs underline outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
                >
                  Download
                  <span className="sr-only">{` the ${item.resolution} export from ${formatDateTime(item.createdAt)}`}</span>
                </a>
              ) : null}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

interface ExportDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ExportDialog({ open, onOpenChange }: ExportDialogProps) {
  const session = useEditorSession();
  const [submission] = useState(() => crypto.randomUUID());
  const [exportId, setExportId] = useState<string | null>(null);
  const [failure, setFailure] = useState<unknown>(null);
  const create = useCreateExport(session.projectId);
  const form = useForm<ExportFormValues>({
    resolver: zodResolver(exportFormSchema),
    defaultValues: { resolution: "1080p" },
  });
  const resolution = useWatch({ control: form.control, name: "resolution" });
  const empty = documentDurationMs(session.document) === 0;
  const estimate = useExportEstimate(
    session.projectId,
    resolution,
    session.version,
    open && !empty && session.status === "idle",
  );

  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await session.flush();
      const view = await create.mutateAsync({
        submission,
        resolution: values.resolution,
        baseVersion: session.versionNow(),
      });
      setExportId(view.id);
    } catch (error) {
      setFailure(error);
    }
  });

  const failureText = failure === null ? null : studioErrorMessage(failure);
  const needsCredits = failure !== null && ApiError.from(failure).code === "insufficient_credits";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Export the video</DialogTitle>
          <DialogDescription>
            Motionile renders the timeline into an MP4 with Content Credentials. Credits are held
            when the export starts and returned if it fails.
          </DialogDescription>
        </DialogHeader>
        {exportId === null ? (
          <form
            noValidate
            aria-label="Export settings"
            className="space-y-4"
            onSubmit={(event) => {
              void submit(event);
            }}
          >
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Resolution</legend>
              {RESOLUTION_OPTIONS.map((option) => (
                <label key={option} className="flex items-center gap-2 text-sm">
                  <input
                    type="radio"
                    value={option}
                    className="size-4 accent-primary"
                    {...form.register("resolution")}
                  />
                  {resolutionLabels[option]}
                </label>
              ))}
            </fieldset>
            <div aria-live="polite" className="rounded-md border p-3 text-sm">
              {empty ? (
                <p>Add at least one clip to the timeline before you export.</p>
              ) : estimate.data === undefined ? (
                estimate.isError ? (
                  <p className="text-destructive">{studioErrorMessage(estimate.error)}</p>
                ) : (
                  <p className="text-muted-foreground">Working out the price</p>
                )
              ) : (
                <p>
                  <span className="font-mono">{formatCredits(estimate.data.credits)}</span>
                  {` credits for ${formatDuration(estimate.data.durationMs)} at ${estimate.data.width.toString()} × ${estimate.data.height.toString()}.`}
                </p>
              )}
            </div>
            {failureText === null ? null : (
              <p role="alert" className="text-sm text-destructive">
                {failureText}
                {needsCredits ? (
                  <>
                    {" "}
                    <Link href="/billing/credits" className="underline">
                      Buy credits
                    </Link>
                  </>
                ) : null}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  onOpenChange(false);
                }}
              >
                Close
              </Button>
              <Button
                type="submit"
                disabled={empty || estimate.data === undefined || create.isPending}
                aria-busy={create.isPending}
              >
                {create.isPending ? (
                  <Loader2Icon
                    aria-hidden="true"
                    className="animate-spin motion-reduce:animate-none"
                  />
                ) : (
                  <Download aria-hidden="true" />
                )}
                {estimate.data === undefined
                  ? "Export"
                  : `Export for ${formatCredits(estimate.data.credits)} credits`}
              </Button>
            </div>
          </form>
        ) : (
          <ExportProgress
            exportId={exportId}
            onDone={() => {
              setExportId(null);
            }}
          />
        )}
        <PastExports projectId={session.projectId} enabled={open} />
      </DialogContent>
    </Dialog>
  );
}
