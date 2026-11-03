import { ImageIcon } from "lucide-react";
import Image from "next/image";

import { aspectDescriptions, aspectLabels } from "@/features/library/schemas/library.schema";
import type { Aspect } from "@/features/library/types/library.types";
import { truncateToLimit } from "@/features/publish-composer/counting";
import type { PlatformRules } from "@/features/publish-composer/rules";
import { isHttpsUrl } from "@/features/publishing/schemas/publishing.schema";
import { cn } from "@/lib/utils/cn";

const frames: Readonly<Record<Aspect, string>> = {
  "16:9": "aspect-video w-full",
  "9:16": "aspect-[9/16] w-40",
  "1:1": "aspect-square w-56",
};

interface PreviewCardProps {
  platformName: string;
  rules: PlatformRules;
  aspect: Aspect;
  posterUrl: string | null;
  versionReady: boolean;
  title: string;
  text: string;
}

export function PreviewCard({
  platformName,
  rules,
  aspect,
  posterUrl,
  versionReady,
  title,
  text,
}: PreviewCardProps) {
  const { kept, cut } = truncateToLimit(rules.counting, text, rules.captionMax);
  const description = `${aspectLabels[aspect]} ${aspectDescriptions[aspect].toLowerCase()}`;
  return (
    <article
      aria-label={`Preview for ${platformName}`}
      className="space-y-3 rounded-lg border bg-background p-3"
    >
      <div
        className={cn(
          "relative mx-auto flex items-center justify-center overflow-hidden rounded-md border bg-elevated",
          frames[aspect],
        )}
      >
        {posterUrl !== null && isHttpsUrl(posterUrl) ? (
          <Image src={posterUrl} alt="" fill unoptimized sizes="224px" className="object-cover" />
        ) : (
          <ImageIcon aria-hidden="true" className="size-8 text-muted-foreground" />
        )}
      </div>
      <p className="text-center text-xs text-muted-foreground">
        {versionReady
          ? `${description} version of your video`
          : `${description} version. Motionile makes it when you publish.`}
      </p>
      {title.trim() === "" ? null : <p className="text-sm font-semibold break-words">{title}</p>}
      {kept === "" && cut === "" ? (
        <p className="text-sm text-muted-foreground">Nothing written yet.</p>
      ) : (
        <p className="text-sm break-words whitespace-pre-wrap">
          {kept}
          {cut === "" ? null : (
            <>
              <span className="sr-only">Beyond the limit: </span>
              <span className="text-destructive line-through">{cut}</span>
            </>
          )}
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        A plain preview of the text and video. {platformName} shows posts in its own way.
      </p>
    </article>
  );
}
