"use client";

import { AudioLines, Film, ImageIcon, Plus, Trash2 } from "lucide-react";
import Image from "next/image";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ImportVideoDialog } from "@/features/studio/components/import-video-dialog";
import { UploadFootage } from "@/features/studio/components/upload-footage";
import { failureCodeMessage, studioErrorMessage } from "@/features/studio/errors";
import { useEditorSession } from "@/features/studio/hooks/use-editor-session";
import { useDeleteAsset } from "@/features/studio/hooks/use-studio-assets";
import { useStudioSettings } from "@/features/studio/hooks/use-studio-settings";
import { isMissing } from "@/features/studio/lib/document";
import { addAssetEdit } from "@/features/studio/lib/edits";
import { formatDuration, spokenDuration } from "@/features/studio/lib/timecode";
import {
  ASSET_DRAG_TYPE,
  assetStatusLabels,
  formatMinutes,
} from "@/features/studio/schemas/studio.schema";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";
import type { StudioAsset } from "@/features/studio/types/studio.types";

const kindIcons = { video: Film, audio: AudioLines, image: ImageIcon } as const;

const statusVariant = (asset: StudioAsset): "outline" | "secondary" | "destructive" => {
  if (asset.status === "failed") {
    return "destructive";
  }
  return asset.status === "ready" ? "secondary" : "outline";
};

function AssetItem({
  asset,
  transcriptDailySeconds,
}: {
  asset: StudioAsset;
  transcriptDailySeconds: number | null;
}) {
  const session = useEditorSession();
  const remove = useDeleteAsset(session.projectId);
  const [failure, setFailure] = useState<string | null>(null);
  const Icon = kindIcons[asset.kind];
  const ready = asset.status === "ready";
  const transcriptAllowance =
    transcriptDailySeconds === null ? "" : ` of ${formatMinutes(transcriptDailySeconds)}`;

  const addToTimeline = () => {
    const edit = addAssetEdit(session.document, asset, useStudioEditorStore.getState().playheadMs);
    if (edit !== null) {
      session.edit(edit.ops, edit.summary);
    }
  };

  return (
    <li
      draggable={ready}
      onDragStart={(event) => {
        event.dataTransfer.setData(ASSET_DRAG_TYPE, asset.id);
        event.dataTransfer.effectAllowed = "copy";
      }}
      className="flex gap-2 rounded-md border bg-background p-2"
    >
      <div className="relative grid h-12 w-20 shrink-0 place-items-center overflow-hidden rounded bg-elevated">
        {isMissing(asset.posterUrl) ? (
          <Icon aria-hidden="true" className="size-5 text-muted-foreground" />
        ) : (
          <Image
            src={asset.posterUrl}
            alt=""
            fill
            unoptimized
            sizes="80px"
            className="object-cover"
          />
        )}
      </div>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="truncate text-sm font-medium" title={asset.label}>
          {asset.label}
        </p>
        <div className="flex flex-wrap items-center gap-1">
          <Badge variant={statusVariant(asset)}>{assetStatusLabels[asset.status]}</Badge>
          {asset.durationMs === null ? null : (
            <span className="font-mono text-xs text-muted-foreground">
              <span aria-hidden="true">{formatDuration(asset.durationMs)}</span>
              <span className="sr-only">{spokenDuration(asset.durationMs)}</span>
            </span>
          )}
        </div>
        {asset.status === "failed" ? (
          <p className="text-xs text-destructive">
            {failureCodeMessage(
              asset.errorCode,
              "This media could not be prepared. Delete it and try another file.",
            )}
          </p>
        ) : null}
        {asset.transcript === "limit_reached" ? (
          <p className="text-xs text-muted-foreground">
            {`No transcript: today's speech-to-text allowance${transcriptAllowance} is used up, so captions and silence cuts are not available for this media. Everything else works.`}
          </p>
        ) : null}
        {failure === null ? null : (
          <p role="alert" className="text-xs text-destructive">
            {failure}
          </p>
        )}
        <div className="flex gap-1">
          <Button variant="ghost" size="sm" disabled={!ready} onClick={addToTimeline}>
            <Plus aria-hidden="true" />
            Add <span className="sr-only">{`${asset.label} to the timeline`}</span>
          </Button>
          <ConfirmDialog
            title="Delete this media?"
            description={`"${asset.label}" is removed from the project.`}
            confirmLabel="Delete media"
            destructive
            error={failure}
            onConfirm={async () => {
              setFailure(null);
              try {
                await remove.mutateAsync(asset.id);
                toast.success("Media deleted.");
              } catch (error) {
                setFailure(studioErrorMessage(error));
                throw error;
              }
            }}
            trigger={
              <Button variant="ghost" size="sm">
                <Trash2 aria-hidden="true" />
                <span className="sr-only">{`Delete ${asset.label}`}</span>
              </Button>
            }
          />
        </div>
      </div>
    </li>
  );
}

interface MediaBinProps {
  startIntent: "import" | "upload" | null;
}

export function MediaBin({ startIntent }: MediaBinProps) {
  const session = useEditorSession();
  const settings = useStudioSettings();
  const [importing, setImporting] = useState(startIntent === "import");
  return (
    <section
      aria-labelledby="media-bin-heading"
      className="flex min-h-0 flex-col border-r bg-surface"
    >
      <div className="space-y-2 border-b p-3">
        <h2 id="media-bin-heading" className="text-sm font-medium">
          Media
        </h2>
        <Button
          variant="outline"
          size="sm"
          className="w-full"
          onClick={() => {
            setImporting(true);
          }}
        >
          <Film aria-hidden="true" />
          Import a Motionile video
        </Button>
        <UploadFootage
          projectId={session.projectId}
          maxBytes={settings.uploadMaxBytes}
          maxSeconds={settings.uploadMaxSeconds}
          maxPerDay={settings.maxAssetsPerDay}
          autoFocus={startIntent === "upload"}
        />
      </div>
      {session.assets.length === 0 ? (
        <p className="p-3 text-sm text-muted-foreground">
          No media yet. Import a video or upload footage, then drag it onto the timeline.
        </p>
      ) : (
        <ul aria-label="Project media" className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
          {session.assets.map((asset) => (
            <AssetItem
              key={asset.id}
              asset={asset}
              transcriptDailySeconds={settings.transcriptDailySeconds}
            />
          ))}
        </ul>
      )}
      <ImportVideoDialog
        projectId={session.projectId}
        open={importing}
        onOpenChange={setImporting}
      />
    </section>
  );
}
