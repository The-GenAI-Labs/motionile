"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useFieldArray, useForm, useWatch } from "react-hook-form";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { Form } from "@/components/ui/form";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useStoryboard } from "@/features/generation/hooks/use-storyboard";
import type { Job } from "@/features/generation/types/generation.types";
import { effectiveDisclosure } from "@/features/library/ai-disclosure";
import { useRenditions } from "@/features/library/hooks/use-renditions";
import { playableRenditions } from "@/features/library/schemas/library.schema";
import type { Aspect } from "@/features/library/types/library.types";
import { CharacterCounter } from "@/features/publish-composer/components/character-counter";
import { ReviewPanel } from "@/features/publish-composer/components/review-panel";
import { ScheduleField } from "@/features/publish-composer/components/schedule-field";
import { TargetEditor } from "@/features/publish-composer/components/target-editor";
import { TargetPicker } from "@/features/publish-composer/components/target-picker";
import { usePlatformsAndAccounts } from "@/features/publish-composer/hooks/use-composer-data";
import { usePublishPublication } from "@/features/publish-composer/hooks/use-publish";
import {
  renderStaleArticles,
  usePublicationReview,
} from "@/features/publish-composer/hooks/use-review";
import { useUserTimeZone } from "@/features/publish-composer/hooks/use-time-zone";
import {
  limitBlockers,
  longestDurationMs,
  needsAccountLimits,
} from "@/features/publish-composer/limits";
import {
  createComposerFormSchema,
  defaultTarget,
  emptyComposerValues,
  MAX_MASTER_CAPTION_CHARS,
  requestFingerprint,
} from "@/features/publish-composer/schemas/composer.schema";
import type {
  ComposerFormValues,
  ValidationIssue,
} from "@/features/publish-composer/types/composer.types";
import { useAccountLimits } from "@/features/publishing/hooks/use-account-limits";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";
import { ShareKitDialog } from "@/features/share-kit/components/share-kit-dialog";

interface ComposerFormProps {
  job: Job;
  renderId: string;
}

const hasBrandedTikTok = (values: ComposerFormValues): boolean =>
  values.targets.some(
    (target) =>
      target.platform === "tiktok" &&
      target.settings["ui_commercial_disclosure"] === true &&
      target.settings["brand_content_toggle"] === true,
  );

export function ComposerForm({ job, renderId }: ComposerFormProps) {
  const router = useRouter();
  const timeZone = useUserTimeZone();
  const storyboard = useStoryboard(job.id, true);
  const title = storyboard.data?.content.title ?? job.query;
  const data = usePlatformsAndAccounts();
  const renditions = useRenditions(renderId);
  const playable = playableRenditions(renditions.data ?? []);
  const posters: Partial<Record<Aspect, string | null>> = Object.fromEntries(
    playable.map((rendition) => [rendition.aspect, rendition.posterUrl ?? null]),
  );
  const availableAspects = playable.map((rendition) => rendition.aspect);

  const form = useForm<ComposerFormValues>({
    resolver: zodResolver(createComposerFormSchema(data.rules)),
    defaultValues: emptyComposerValues(),
  });
  const { fields, append, remove } = useFieldArray({ control: form.control, name: "targets" });
  const values = useWatch({ control: form.control }) as ComposerFormValues;
  const review = usePublicationReview();
  const publisher = usePublishPublication();
  const [prepareError, setPrepareError] = useState<unknown>(null);
  const context = { jobId: job.id, timezone: timeZone, rules: data.rules };
  const limits = useAccountLimits(
    fields.filter((field) => needsAccountLimits(field.platform)).map((field) => field.accountId),
  );
  const blockers = limitBlockers({
    targets: values.targets,
    accounts: data.accounts,
    limits,
    videoDurationMs: longestDurationMs(playable),
  });

  const jobDisclosure = effectiveDisclosure(job.aiDisclosure);
  const selected = new Set(fields.map((field) => field.accountId));
  const result = review.result;
  const stale = result !== null && result.fingerprint !== requestFingerprint(values, context);

  const toggle = (account: PublishingAccount, on: boolean) => {
    if (on) {
      const rules = data.rules[account.platform];
      if (rules !== undefined) {
        append(
          defaultTarget(
            account,
            {
              title,
              masterCaption: form.getValues("masterCaption"),
              availableAspects,
              aiDisclosure: jobDisclosure,
            },
            rules,
          ),
        );
      }
      return;
    }
    const position = fields.findIndex((field) => field.accountId === account.id);
    if (position >= 0) {
      remove(position);
    }
  };

  const applyToAll = () => {
    const master = form.getValues("masterCaption");
    fields.forEach((field, position) => {
      if (data.rules[field.platform]?.kind === "video") {
        form.setValue(`targets.${position}.caption`, master, { shouldDirty: true });
      }
    });
  };

  const submit = form.handleSubmit(async (formValues) => {
    setPrepareError(null);
    try {
      const prepared = await renderStaleArticles(formValues);
      form.setValue("targets", prepared.targets);
      await review.review({ values: prepared, context });
    } catch (failure) {
      setPrepareError(failure);
    }
  });

  const publish = async () => {
    if (result === null) {
      return;
    }
    const publication = await publisher.publish(result.publication.id);
    if (publication !== null) {
      router.push(`/publications/${publication.id}` as Route);
    }
  };

  const issuesFor = (accountId: string): readonly ValidationIssue[] => {
    if (result === null || stale) {
      return [];
    }
    const target = result.publication.targets.find((item) => item.accountId === accountId);
    return result.validation.targets.find((item) => item.targetId === target?.id)?.issues ?? [];
  };

  const firstVideo = values.targets.find((target) => data.rules[target.platform]?.kind === "video");
  const writtenArticle =
    values.targets.find((target) => (target.article?.markdown ?? "") !== "")?.article ?? null;
  const shareCaption = [firstVideo?.caption, values.masterCaption]
    .map((text) => text?.trim() ?? "")
    .find((text) => text !== "");
  const shareArticle =
    writtenArticle === null
      ? null
      : { markdown: writtenArticle.markdown, html: writtenArticle.html };
  const targetsProblem =
    form.formState.errors.targets?.message ?? form.formState.errors.targets?.root?.message;
  const hasErrors = form.formState.isSubmitted && Object.keys(form.formState.errors).length > 0;
  const masterUsed = Array.from(values.masterCaption).length;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Publish your video"
        eyebrow="Publish"
        description={`Choose where ${title} goes, adjust the text for each platform and check the cost before anything is posted.`}
        actions={
          <ShareKitDialog
            jobId={job.id}
            renderId={renderId}
            title={title}
            caption={shareCaption}
            article={shareArticle}
          />
        }
      />
      <Form {...form}>
        <form
          noValidate
          className="space-y-8"
          onSubmit={(event) => {
            void submit(event);
          }}
        >
          <section aria-labelledby="where-heading" className="space-y-4">
            <h2 id="where-heading" className="text-xl font-semibold">
              Where to publish
            </h2>
            {data.isPending ? (
              <Skeleton className="h-40 w-full" />
            ) : data.isError ? (
              <div role="alert" className="space-y-2">
                <p className="text-destructive">Your accounts could not be loaded.</p>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    data.refetch();
                  }}
                >
                  Try again
                </Button>
              </div>
            ) : (
              <TargetPicker
                accounts={data.accounts}
                platforms={data.platforms}
                selected={selected}
                onToggle={toggle}
              />
            )}
            {targetsProblem === undefined ? null : (
              <p role="alert" className="text-sm text-destructive">
                {targetsProblem}
              </p>
            )}
          </section>
          {fields.length === 0 ? null : (
            <>
              <section aria-labelledby="master-heading" className="space-y-2">
                <h2 id="master-heading" className="text-xl font-semibold">
                  Master caption
                </h2>
                <Label htmlFor="master-caption">Text for every video platform</Label>
                <Textarea
                  id="master-caption"
                  rows={4}
                  aria-describedby="master-caption-count"
                  {...form.register("masterCaption")}
                />
                <CharacterCounter
                  id="master-caption-count"
                  used={masterUsed}
                  limit={MAX_MASTER_CAPTION_CHARS}
                  method="characters"
                />
                <Button type="button" variant="outline" size="sm" onClick={applyToAll}>
                  Apply to all
                </Button>
              </section>
              <section aria-labelledby="accounts-heading" className="space-y-4">
                <h2 id="accounts-heading" className="text-xl font-semibold">
                  Each platform
                </h2>
                {fields.map((field, position) => {
                  const account = data.accounts.find((item) => item.id === field.accountId);
                  const rules = data.rules[field.platform];
                  return account === undefined || rules === undefined ? null : (
                    <TargetEditor
                      key={field.id}
                      index={position}
                      account={account}
                      rules={rules}
                      limits={limits.find((item) => item.accountId === account.id)}
                      blockers={blockers.filter((blocker) => blocker.accountId === account.id)}
                      jobId={job.id}
                      posters={posters}
                      issues={issuesFor(account.id)}
                      jobDisclosure={jobDisclosure}
                      disclosure={
                        result?.publication.targets.find((item) => item.accountId === account.id)
                          ?.disclosure
                      }
                    />
                  );
                })}
              </section>
              <section aria-labelledby="schedule-heading" className="space-y-3">
                <h2 id="schedule-heading" className="text-xl font-semibold">
                  Timing
                </h2>
                <ScheduleField timeZone={timeZone} />
              </section>
              {hasErrors ? (
                <p role="alert" className="text-sm text-destructive">
                  Some details need your attention. Check the fields marked in red.
                </p>
              ) : null}
              <ReviewPanel
                result={result}
                stale={stale}
                mode={values.scheduleMode}
                isReviewing={review.isReviewing}
                isPublishing={publisher.isPublishing}
                reviewError={prepareError ?? review.error}
                publishError={publisher.error}
                blockers={blockers}
                showTikTokConsent={values.targets.some((target) => target.platform === "tiktok")}
                brandedTikTok={hasBrandedTikTok(values)}
                onPublish={() => {
                  void publish();
                }}
              />
            </>
          )}
        </form>
      </Form>
    </div>
  );
}
