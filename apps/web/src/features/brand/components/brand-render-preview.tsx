"use client";

import { ClapperboardIcon, Loader2Icon, RefreshCwIcon } from "lucide-react";
import Image from "next/image";

import { Button } from "@/components/ui/button";
import { brandErrorMessage, brandPreviewFailureMessage } from "@/features/brand/errors";
import {
  useBrandRenderPreview,
  useRequestBrandPreview,
} from "@/features/brand/hooks/use-brand-render-preview";
import type { BrandPreviewStill, BrandRenderPreview } from "@/features/brand/types/brand.types";
import { safeHref } from "@/features/generation/schemas/job-context.schema";

type PreviewScene = BrandRenderPreview["scenes"][number];

export const PREVIEW_SCENE_LABELS: Readonly<Record<PreviewScene, string>> = {
  intro: "Logo intro",
  endCard: "End card",
};

function StillFigure({ still }: { still: BrandPreviewStill }) {
  const source = safeHref(still.url);
  const label = `${PREVIEW_SCENE_LABELS[still.scene]} at ${still.aspect}`;
  return (
    <li>
      <figure className="space-y-1">
        <span className="block overflow-hidden rounded-md border bg-elevated">
          {source === null ? (
            <span className="block p-2 text-xs text-muted-foreground">{label} unavailable</span>
          ) : (
            <Image
              src={source}
              alt={label}
              width={still.width}
              height={still.height}
              unoptimized
              sizes="7rem"
              className="h-auto w-full"
            />
          )}
        </span>
        <figcaption className="text-center font-mono text-xs text-muted-foreground">
          {still.aspect}
        </figcaption>
      </figure>
    </li>
  );
}

function SceneStills({ scene, preview }: { scene: PreviewScene; preview: BrandRenderPreview }) {
  const stills = preview.aspects.flatMap((aspect) =>
    preview.stills.filter((still) => still.scene === scene && still.aspect === aspect),
  );
  if (stills.length === 0) {
    return null;
  }
  const label = PREVIEW_SCENE_LABELS[scene];
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">{label}</h3>
      <ul aria-label={`${label} stills`} className="grid grid-cols-3 items-start gap-2">
        {stills.map((still) => (
          <StillFigure key={`${still.scene}-${still.aspect}`} still={still} />
        ))}
      </ul>
    </div>
  );
}

function PreviewStatus({ preview }: { preview: BrandRenderPreview | null }) {
  if (preview === null) {
    return null;
  }
  if (preview.status === "pending") {
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-subtle-foreground">
        <Loader2Icon
          aria-hidden="true"
          className="size-4 animate-spin motion-reduce:animate-none"
        />
        Rendering the stills. This usually takes under a minute.
      </p>
    );
  }
  if (preview.status === "failed") {
    return (
      <p role="alert" className="text-sm text-destructive">
        {brandPreviewFailureMessage(preview.errorCode)}
      </p>
    );
  }
  return preview.outdated ? (
    <p role="status" className="text-sm text-subtle-foreground">
      These stills show an earlier version of the profile. Render again to see your saved changes.
    </p>
  ) : null;
}

export function BrandRenderPreviewPanel({ profileId }: { profileId: string }) {
  const query = useBrandRenderPreview(profileId);
  const request = useRequestBrandPreview(profileId);
  const preview = query.data ?? null;
  const pending = preview?.status === "pending" || request.isPending;
  return (
    <section aria-labelledby="brand-render-preview-heading" className="space-y-3">
      <div className="space-y-1">
        <h2 id="brand-render-preview-heading" className="text-lg font-semibold">
          Rendered stills
        </h2>
        <p className="text-sm text-subtle-foreground">
          See the saved logo intro and end card exactly as videos render them, at 16:9, 9:16 and
          1:1. Previews are free.
        </p>
      </div>
      {query.isError ? (
        <div role="alert" className="space-y-2 text-sm">
          <p className="text-destructive">{brandErrorMessage(query.error)}</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void query.refetch();
            }}
          >
            <RefreshCwIcon aria-hidden="true" /> Try again
          </Button>
        </div>
      ) : null}
      <PreviewStatus preview={preview} />
      {request.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {brandErrorMessage(request.error)}
        </p>
      ) : null}
      {preview !== null && preview.status === "ready" ? (
        <div className="space-y-4">
          {preview.scenes.map((scene) => (
            <SceneStills key={scene} scene={scene} preview={preview} />
          ))}
        </div>
      ) : null}
      <Button
        type="button"
        variant="outline"
        disabled={pending || query.isPending}
        aria-busy={pending}
        onClick={() => {
          request.mutate();
        }}
      >
        {pending ? (
          <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        ) : (
          <ClapperboardIcon aria-hidden="true" />
        )}
        {preview === null ? "Render preview" : "Render again"}
      </Button>
    </section>
  );
}
