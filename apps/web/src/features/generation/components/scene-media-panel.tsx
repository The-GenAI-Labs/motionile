"use client";

import {
  ImageIcon,
  ImageOffIcon,
  RefreshCwIcon,
  SearchIcon,
  SparklesIcon,
  UploadIcon,
} from "lucide-react";
import Image from "next/image";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SceneUploadDialog } from "@/features/generation/components/scene-upload-dialog";
import { StockPicker } from "@/features/generation/components/stock-picker";
import { useSceneUpload, useStockItem } from "@/features/generation/hooks/use-scene-media";
import { safeHref } from "@/features/generation/schemas/job-context.schema";
import { mediaRoleLabels, stockKindOf } from "@/features/generation/schemas/scene-media.schema";
import type { MediaSelectionDraft } from "@/features/generation/schemas/storyboard.schema";
import type { MediaRequest, SceneMedia } from "@/features/generation/types/generation.types";
import { formatCredits } from "@/lib/utils/format";

export interface SceneMediaSettings {
  imageCredits: number | null;
  generationEnabled: boolean;
  stockEnabled: boolean;
  uploadsEnabled: boolean;
  uploadMaxBytes: number;
}

function Preview({ src, alt }: { src: string | null; alt: string }) {
  const [failed, setFailed] = useState(false);
  const href = safeHref(src);
  if (href === null || failed) {
    return (
      <span className="grid size-full place-items-center text-muted-foreground">
        <ImageOffIcon aria-hidden="true" className="size-5" />
      </span>
    );
  }
  return (
    <Image
      src={href}
      alt={alt}
      fill
      unoptimized
      sizes="10rem"
      className="object-cover"
      onError={() => {
        setFailed(true);
      }}
    />
  );
}

const currentStatusText = (current: SceneMedia | undefined): string | null => {
  if (current === undefined) {
    return null;
  }
  if (current.status === "fallback") {
    return "No fitting image was found, so this part of the scene is drawn in code.";
  }
  if (current.status === "pending") {
    return "The image is being prepared.";
  }
  return current.status === "removed" ? "The image was removed." : null;
};

interface MediaRequestCardProps {
  request: MediaRequest;
  number: number;
  sceneNumber: number;
  selection: MediaSelectionDraft;
  current: SceneMedia | undefined;
  settings: SceneMediaSettings;
  error: string | undefined;
  onChange: (next: MediaSelectionDraft) => void;
}

function MediaRequestCard({
  request,
  number,
  sceneNumber,
  selection,
  current,
  settings,
  error,
  onChange,
}: MediaRequestCardProps) {
  const [picking, setPicking] = useState(false);
  const [uploading, setUploading] = useState(false);
  const stock = useStockItem(
    selection.kind === "stock" ? selection.provider : null,
    selection.kind === "stock" ? selection.stockId : null,
    stockKindOf(request),
  );
  const upload = useSceneUpload(selection.kind === "upload" ? selection.assetId : null);
  const role = mediaRoleLabels[request.role];
  const suffix = `for scene ${String(sceneNumber)}, ${role.toLowerCase()} ${String(number)}`;
  const set = (kind: MediaSelectionDraft["kind"]) => {
    onChange({ requestId: request.id, kind, provider: null, stockId: null, assetId: null });
  };
  const choiceText = (() => {
    if (selection.kind === "regenerate") {
      return settings.imageCredits === null
        ? "A new image is generated after you approve."
        : `A new image is generated after you approve. It costs ${formatCredits(settings.imageCredits)} credits.`;
    }
    if (selection.kind === "stock") {
      return stock.data ? `Stock media chosen: ${stock.data.attribution}.` : "Stock media chosen.";
    }
    if (selection.kind === "upload") {
      return "Your uploaded image is used.";
    }
    if (selection.kind === "none") {
      return "No image. This part of the scene is drawn in code.";
    }
    return current?.status === "ready"
      ? "Motionile keeps the image shown here."
      : "Motionile chooses an image after you approve the storyboard.";
  })();
  const previewSrc =
    selection.kind === "stock"
      ? (stock.data?.previewUrl ?? null)
      : selection.kind === "upload"
        ? (upload.data?.previewUrl ?? null)
        : selection.kind === "none"
          ? null
          : (current?.previewUrl ?? null);
  const status = selection.kind === "auto" ? currentStatusText(current) : null;
  const credit = selection.kind === "auto" ? current?.credit?.attribution : null;
  const canGenerate = settings.generationEnabled && request.role !== "b-roll";
  return (
    <li
      aria-label={`${role} ${String(number)} for scene ${String(sceneNumber)}`}
      className="grid gap-3 rounded-lg border p-3 sm:grid-cols-[10rem_minmax(0,1fr)]"
    >
      <span className="relative block aspect-video overflow-hidden rounded-md bg-elevated">
        {previewSrc === null ? (
          <span className="grid size-full place-items-center text-muted-foreground">
            <ImageIcon aria-hidden="true" className="size-5" />
          </span>
        ) : (
          <Preview src={previewSrc} alt={request.altText} />
        )}
      </span>
      <div className="space-y-2">
        <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
          {role}
          {selection.kind === "auto" && current?.aiGenerated === true ? (
            <Badge variant="outline">Generated image</Badge>
          ) : null}
        </p>
        <p className="text-sm text-subtle-foreground">{request.description}</p>
        <p className="text-xs text-muted-foreground">{`Alt text: ${request.altText}`}</p>
        <p className="text-xs">{choiceText}</p>
        {status === null ? null : <p className="text-xs text-muted-foreground">{status}</p>}
        {credit === null || credit === undefined ? null : (
          <p className="text-xs text-muted-foreground">{credit}</p>
        )}
        {error === undefined ? null : (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          {selection.kind === "auto" ? null : (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                set("auto");
              }}
            >
              <SparklesIcon aria-hidden="true" />
              Let Motionile choose <span className="sr-only">{suffix}</span>
            </Button>
          )}
          {canGenerate && selection.kind !== "regenerate" ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                set("regenerate");
              }}
            >
              <RefreshCwIcon aria-hidden="true" />
              Generate a new image <span className="sr-only">{suffix}</span>
            </Button>
          ) : null}
          {settings.stockEnabled ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setPicking(true);
              }}
            >
              <SearchIcon aria-hidden="true" />
              Choose stock media <span className="sr-only">{suffix}</span>
            </Button>
          ) : null}
          {settings.uploadsEnabled ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setUploading(true);
              }}
            >
              <UploadIcon aria-hidden="true" />
              Upload your own <span className="sr-only">{suffix}</span>
            </Button>
          ) : null}
          {selection.kind === "none" ? null : (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                set("none");
              }}
            >
              <ImageOffIcon aria-hidden="true" />
              Remove image <span className="sr-only">{suffix}</span>
            </Button>
          )}
        </div>
      </div>
      {picking ? (
        <StockPicker
          open={picking}
          onOpenChange={setPicking}
          request={request}
          sceneNumber={sceneNumber}
          onChosen={(item) => {
            onChange({
              requestId: request.id,
              kind: "stock",
              provider: item.provider,
              stockId: item.stockId,
              assetId: null,
            });
          }}
        />
      ) : null}
      {uploading ? (
        <SceneUploadDialog
          open={uploading}
          onOpenChange={setUploading}
          sceneNumber={sceneNumber}
          maxBytes={settings.uploadMaxBytes}
          onUploaded={(stored) => {
            onChange({
              requestId: request.id,
              kind: "upload",
              provider: null,
              stockId: null,
              assetId: stored.assetId,
            });
          }}
        />
      ) : null}
    </li>
  );
}

interface SceneMediaPanelProps {
  sceneNumber: number;
  requests: readonly MediaRequest[];
  selections: readonly MediaSelectionDraft[];
  current: readonly SceneMedia[];
  settings: SceneMediaSettings;
  errors: readonly (string | undefined)[];
  onChange: (requestId: string, next: MediaSelectionDraft) => void;
}

export function SceneMediaPanel({
  sceneNumber,
  requests,
  selections,
  current,
  settings,
  errors,
  onChange,
}: SceneMediaPanelProps) {
  if (requests.length === 0) {
    return null;
  }
  return (
    <section
      aria-label={`Images for scene ${String(sceneNumber)}`}
      className="space-y-2 rounded-lg bg-background/40 p-3"
    >
      <h4 className="text-sm font-medium">{`Images for scene ${String(sceneNumber)}`}</h4>
      <ul className="space-y-2">
        {requests.map((request, index) => {
          const selection = selections.find((item) => item.requestId === request.id) ?? {
            requestId: request.id,
            kind: "auto" as const,
            provider: null,
            stockId: null,
            assetId: null,
          };
          const selectionIndex = selections.findIndex((item) => item.requestId === request.id);
          return (
            <MediaRequestCard
              key={request.id}
              request={request}
              number={index + 1}
              sceneNumber={sceneNumber}
              selection={selection}
              current={current.find((item) => item.requestId === request.id)}
              settings={settings}
              error={selectionIndex >= 0 ? errors[selectionIndex] : undefined}
              onChange={(next) => {
                onChange(request.id, next);
              }}
            />
          );
        })}
      </ul>
    </section>
  );
}
