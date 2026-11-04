"use client";

import { useId, useState } from "react";
import { useFormContext, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { RegenerateControl } from "@/features/publish-composer/components/regenerate-control";
import { useGenerateArticle } from "@/features/publish-composer/hooks/use-generate-text";
import type { PlatformRules } from "@/features/publish-composer/rules";
import type {
  ArticleDraftResult,
  ArticleFormValue,
  ComposerFormValues,
} from "@/features/publish-composer/types/composer.types";
import type { Platform } from "@/features/publishing/types/publishing.types";
import { LazyMarkdownEditor } from "@/features/skills/components/lazy-markdown-editor";
import { LazyMarkdownPreview } from "@/features/skills/components/lazy-markdown-preview";

export const emptyArticle = (): ArticleFormValue => ({
  title: "",
  summary: "",
  markdown: "",
  html: "",
  renderedMarkdown: "",
});

const articleFromDraft = (draft: ArticleDraftResult): ArticleFormValue => ({
  title: draft.title,
  summary: draft.summary,
  markdown: draft.markdown,
  html: draft.html,
  renderedMarkdown: draft.markdown,
});

interface ArticleEditorProps {
  index: number;
  jobId: string;
  platform: Platform;
  rules: PlatformRules;
}

export function ArticleEditor({ index, jobId, platform, rules }: ArticleEditorProps) {
  const labelId = useId();
  const editorId = useId();
  const { control, setValue } = useFormContext<ComposerFormValues>();
  const article = useWatch({ control, name: `targets.${index}.article` });
  const generate = useGenerateArticle();
  const [tab, setTab] = useState("write");

  const apply = (draft: ArticleDraftResult) => {
    const options = { shouldDirty: true } as const;
    setValue(`targets.${index}.article`, articleFromDraft(draft), options);
    if (rules.titleMax === null || Array.from(draft.title).length <= rules.titleMax) {
      setValue(`targets.${index}.title`, draft.title, options);
    }
    setValue(`targets.${index}.caption`, draft.summary, options);
    const limit = rules.hashtagMax ?? draft.tags.length;
    setValue(`targets.${index}.hashtags`, draft.tags.slice(0, limit), options);
  };

  const run = async (instructions: string | null): Promise<boolean> => {
    try {
      apply(await generate.mutateAsync({ jobId, platform, instructions }));
      return true;
    } catch {
      return false;
    }
  };

  return (
    <section aria-labelledby={labelId} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 id={labelId} className="text-sm font-medium">
          Article
        </h4>
        <RegenerateControl
          triggerLabel={article === null ? "Write the article" : "Rewrite the article"}
          actionLabel={article === null ? "Write article" : "Rewrite article"}
          isPending={generate.isPending}
          error={generate.error}
          onGenerate={run}
        />
      </div>
      {article === null ? (
        <div className="space-y-2 rounded-md border border-dashed p-4 text-sm text-muted-foreground">
          <p>
            Motionile writes an article from your storyboard, narration and sources. You can also
            write it yourself.
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setValue(`targets.${index}.article`, emptyArticle(), { shouldDirty: true });
            }}
          >
            Write it myself
          </Button>
        </div>
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="write">Write</TabsTrigger>
            <TabsTrigger value="preview">Preview</TabsTrigger>
          </TabsList>
          <TabsContent value="write">
            <LazyMarkdownEditor
              id={editorId}
              labelledBy={labelId}
              value={article.markdown}
              onChange={(next) => {
                setValue(`targets.${index}.article.markdown`, next, { shouldDirty: true });
              }}
            />
          </TabsContent>
          <TabsContent value="preview">
            <LazyMarkdownPreview source={article.markdown} label="Article preview" />
          </TabsContent>
        </Tabs>
      )}
    </section>
  );
}
