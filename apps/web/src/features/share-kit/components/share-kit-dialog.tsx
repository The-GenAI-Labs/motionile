"use client";

import { PackageIcon } from "lucide-react";
import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { useRenditions } from "@/features/library/hooks/use-renditions";
import { KitArticle, type KitArticleText } from "@/features/share-kit/components/kit-article";
import { KitCaption } from "@/features/share-kit/components/kit-caption";
import { KitDeviceShare } from "@/features/share-kit/components/kit-device-share";
import { KitDownloads } from "@/features/share-kit/components/kit-downloads";
import { KitSharePage } from "@/features/share-kit/components/kit-share-page";

export interface ShareKitProps {
  jobId: string;
  renderId: string;
  title: string;
  caption?: string | undefined;
  article?: KitArticleText | null | undefined;
  trigger?: ReactNode;
}

type ContentProps = Omit<ShareKitProps, "trigger">;

function ShareKitContent({ jobId, renderId, title, caption, article }: ContentProps) {
  const renditions = useRenditions(renderId);
  const [text, setText] = useState(caption ?? title);
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [written, setWritten] = useState<KitArticleText | null>(article ?? null);
  return (
    <div className="max-h-[70vh] space-y-6 overflow-y-auto pr-1">
      <KitDownloads renditions={renditions.data} failed={renditions.isError} />
      <KitDeviceShare renditions={renditions.data} title={title} caption={text} />
      <KitCaption caption={text} shareUrl={shareUrl} onChange={setText} />
      <KitSharePage
        jobId={jobId}
        renditions={renditions.data}
        shareUrl={shareUrl}
        onCreated={setShareUrl}
      />
      <KitArticle jobId={jobId} article={written} shareUrl={shareUrl} onGenerated={setWritten} />
    </div>
  );
}

export function ShareKitDialog({ trigger, ...props }: ShareKitProps) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {trigger ?? (
          <Button type="button" variant="outline" size="sm">
            <PackageIcon aria-hidden="true" /> Share kit
          </Button>
        )}
      </DialogTrigger>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Share kit</DialogTitle>
          <DialogDescription>
            Everything you need to post {props.title} yourself on platforms Motionile does not
            publish to, such as Medium and Substack.
          </DialogDescription>
        </DialogHeader>
        {open ? <ShareKitContent {...props} /> : null}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button">Done</Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
