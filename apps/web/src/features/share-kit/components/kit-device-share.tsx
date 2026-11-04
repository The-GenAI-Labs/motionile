"use client";

import { Loader2Icon, Share2Icon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { playableRenditions } from "@/features/library/schemas/library.schema";
import type { Rendition } from "@/features/library/types/library.types";
import { shareVideoFile } from "@/features/share-kit/clipboard";
import { useCanShareFiles } from "@/features/share-kit/hooks/use-can-share-files";

interface KitDeviceShareProps {
  renditions: readonly Rendition[] | undefined;
  title: string;
  caption: string;
}

const FAILURE =
  "The video could not be prepared for sharing. Download it above and share it from your files.";

export function KitDeviceShare({ renditions, title, caption }: KitDeviceShareProps) {
  const supported = useCanShareFiles();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const preferred = playableRenditions(renditions ?? []).find(
    (rendition) => rendition.aspect === "9:16",
  );
  const rendition = preferred ?? playableRenditions(renditions ?? [])[0];

  if (!supported) {
    return null;
  }

  const run = async () => {
    if (rendition === undefined) {
      return;
    }
    setBusy(true);
    setFailed(false);
    try {
      const response = await fetch(rendition.url, { credentials: "include" });
      if (!response.ok) {
        setFailed(true);
        return;
      }
      const blob = await response.blob();
      const file = new File([blob], `${rendition.aspect.replace(":", "x")}.mp4`, {
        type: blob.type === "" ? "video/mp4" : blob.type,
      });
      const outcome = await shareVideoFile(file, { title, text: caption });
      setFailed(outcome === "unavailable");
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="kit-device" className="space-y-2">
      <h3 id="kit-device" className="text-sm font-semibold">
        Share from this device
      </h3>
      <p className="text-sm text-muted-foreground">
        Open your device&apos;s share sheet with the video file and caption attached.
      </p>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={busy || rendition === undefined}
        aria-busy={busy}
        onClick={() => {
          void run();
        }}
      >
        {busy ? (
          <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        ) : (
          <Share2Icon aria-hidden="true" />
        )}
        Share video file
      </Button>
      {failed ? (
        <p role="alert" className="text-sm text-destructive">
          {FAILURE}
        </p>
      ) : null}
    </section>
  );
}
