"use client";

import { ExternalLinkIcon } from "lucide-react";

import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { CopyButton } from "@/features/share-kit/components/copy-button";
import { composerLinks } from "@/features/share-kit/composer-links";

interface KitCaptionProps {
  caption: string;
  shareUrl: string | null;
  onChange: (next: string) => void;
}

export function KitCaption({ caption, shareUrl, onChange }: KitCaptionProps) {
  const links = composerLinks(caption.trim(), shareUrl);
  return (
    <section aria-labelledby="kit-caption" className="space-y-3">
      <h3 id="kit-caption" className="text-sm font-semibold">
        Caption
      </h3>
      <div className="space-y-2">
        <Label htmlFor="kit-caption-text">Text to post</Label>
        <Textarea
          id="kit-caption-text"
          rows={4}
          value={caption}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        />
        <CopyButton
          value={caption.trim()}
          label="Copy caption"
          success="Caption copied"
          disabled={caption.trim() === ""}
        />
      </div>
      <div className="space-y-2">
        <p className="text-sm text-muted-foreground">
          Open a composer with the text filled in. You post it yourself on the platform.
        </p>
        <ul aria-label="Composer links" className="space-y-2">
          {links.map((link) => (
            <li key={link.id} className="space-y-0.5 text-sm">
              {link.href === null ? (
                <span className="text-muted-foreground">{`Post on ${link.label}`}</span>
              ) : (
                <a
                  href={link.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-sm font-medium underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
                >
                  {`Post on ${link.label}`}
                  <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
                  <span className="sr-only">(opens in a new tab)</span>
                </a>
              )}
              {link.note === null ? null : (
                <p className="text-xs text-muted-foreground">{link.note}</p>
              )}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
