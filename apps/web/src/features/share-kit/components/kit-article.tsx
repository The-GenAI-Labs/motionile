"use client";

import { ExternalLinkIcon, Loader2Icon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { composerErrorMessage } from "@/features/publish-composer/errors";
import { useGenerateArticle } from "@/features/publish-composer/hooks/use-generate-text";
import { CopyButton } from "@/features/share-kit/components/copy-button";
import { MEDIUM_IMPORT_URL } from "@/features/share-kit/composer-links";

export interface KitArticleText {
  markdown: string;
  html: string;
}

export const GENERIC_ARTICLE_PLATFORM = "ghost";

interface KitArticleProps {
  jobId: string;
  article: KitArticleText | null;
  shareUrl: string | null;
  onGenerated: (article: KitArticleText) => void;
}

export function KitArticle({ jobId, article, shareUrl, onGenerated }: KitArticleProps) {
  const generate = useGenerateArticle();

  const write = async () => {
    try {
      const draft = await generate.mutateAsync({
        jobId,
        platform: GENERIC_ARTICLE_PLATFORM,
        instructions: null,
      });
      onGenerated({ markdown: draft.markdown, html: draft.html });
    } catch {
      return;
    }
  };

  return (
    <section aria-labelledby="kit-article" className="space-y-3">
      <h3 id="kit-article" className="text-sm font-semibold">
        Article
      </h3>
      {article === null ? (
        <div className="space-y-2">
          <p className="text-sm text-muted-foreground">
            Write an article from your video to paste into Medium, Substack or any blog.
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={generate.isPending}
            aria-busy={generate.isPending}
            onClick={() => {
              void write();
            }}
          >
            {generate.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Write the article
          </Button>
          {generate.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {composerErrorMessage(generate.error)}
            </p>
          ) : null}
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <CopyButton
              value={article.markdown}
              label="Copy article as Markdown"
              success="Markdown copied"
            />
            <CopyButton value={article.html} label="Copy article as HTML" success="HTML copied" />
          </div>
          <div className="space-y-1 rounded-md border bg-background p-3 text-sm">
            <p className="font-medium">Medium</p>
            <p className="text-muted-foreground">
              Medium has no publishing API. Copy the Markdown, then give Medium&apos;s import tool
              the address of your share page.
            </p>
            {shareUrl === null ? (
              <p className="text-xs text-muted-foreground">Create the share page first.</p>
            ) : (
              <a
                href={MEDIUM_IMPORT_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-sm font-medium underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
              >
                Open Medium&apos;s import tool
                <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
                <span className="sr-only">(opens in a new tab)</span>
              </a>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
