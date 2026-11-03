"use client";

import { CopyIcon, Loader2Icon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { libraryErrorMessage } from "@/features/library/errors";
import { useCreateShareLink } from "@/features/library/hooks/use-library";
import { ASPECT_ORDER, playableRenditions } from "@/features/library/schemas/library.schema";
import type { Rendition } from "@/features/library/types/library.types";
import { copyText } from "@/features/share-kit/clipboard";

interface KitSharePageProps {
  jobId: string;
  renditions: readonly Rendition[] | undefined;
  shareUrl: string | null;
  onCreated: (url: string) => void;
}

export function KitSharePage({ jobId, renditions, shareUrl, onCreated }: KitSharePageProps) {
  const create = useCreateShareLink(jobId);
  const ready = playableRenditions(renditions ?? []);
  const aspect = ASPECT_ORDER.find((candidate) =>
    ready.some((rendition) => rendition.aspect === candidate),
  );

  const run = async () => {
    if (aspect === undefined) {
      return;
    }
    try {
      const link = await create.mutateAsync({ aspect, allowIndexing: false });
      onCreated(link.url);
    } catch {
      return;
    }
  };

  return (
    <section aria-labelledby="kit-share-page" className="space-y-2">
      <h3 id="kit-share-page" className="text-sm font-semibold">
        Public share page
      </h3>
      <p className="text-sm text-muted-foreground">
        LinkedIn, Facebook and Medium need a web address for your video. The page opens without
        signing in and search engines are asked not to index it.
      </p>
      {shareUrl === null ? (
        <>
          <p className="text-xs text-muted-foreground">
            Creating a page turns off any earlier public link to this video.
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={aspect === undefined || create.isPending}
            aria-busy={create.isPending}
            onClick={() => {
              void run();
            }}
          >
            {create.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Create share page
          </Button>
          {create.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {libraryErrorMessage(create.error)}
            </p>
          ) : null}
        </>
      ) : (
        <div className="space-y-2">
          <Label htmlFor="kit-share-url">Share page address</Label>
          <div className="flex gap-2">
            <Input
              id="kit-share-url"
              readOnly
              value={shareUrl}
              className="font-mono text-xs"
              onFocus={(event) => {
                event.currentTarget.select();
              }}
            />
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                void copyText(shareUrl).then((copied) => {
                  if (copied) {
                    toast.success("Address copied");
                  } else {
                    toast.error("The address could not be copied. Select it and copy it by hand.");
                  }
                });
              }}
            >
              <CopyIcon aria-hidden="true" /> Copy address
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
