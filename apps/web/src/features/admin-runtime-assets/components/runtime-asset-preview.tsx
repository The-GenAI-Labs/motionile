"use client";

import { ImageOffIcon } from "lucide-react";
import Image from "next/image";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useRefreshRuntimeAssets } from "@/features/admin-runtime-assets/hooks/use-runtime-assets";
import type { RuntimeAsset } from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";

const PREVIEW_SIZE = 64;
const WEB_URL = /^https?:\/\//;

export function RuntimeAssetPreview({ asset }: { asset: RuntimeAsset }) {
  const [failed, setFailed] = useState(false);
  const refresh = useRefreshRuntimeAssets();
  const src = asset.previewUrl;

  if (failed) {
    return (
      <div role="alert" className="flex items-center gap-2 text-sm text-destructive">
        <span>The preview link expired.</span>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            setFailed(false);
            void refresh();
          }}
        >
          Refresh preview
        </Button>
      </div>
    );
  }
  if (!src || !WEB_URL.test(src)) {
    return (
      <span className="flex size-16 items-center justify-center rounded-md border border-border text-muted-foreground">
        <ImageOffIcon aria-hidden="true" className="size-5" />
        <span className="sr-only">No preview</span>
      </span>
    );
  }
  return (
    <Image
      src={src}
      alt={`Preview of ${asset.title}`}
      width={PREVIEW_SIZE}
      height={PREVIEW_SIZE}
      unoptimized
      className="size-16 rounded-md border border-border bg-background object-contain"
      onError={() => {
        setFailed(true);
      }}
    />
  );
}
