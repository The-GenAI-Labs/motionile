"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, StarIcon } from "lucide-react";
import { Controller, useForm, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { generationErrorMessage } from "@/features/generation/errors";
import { useSubmitFeedback } from "@/features/generation/hooks/use-feedback";
import {
  FEEDBACK_COMMENT_MAX_CHARS,
  FEEDBACK_RATING_MAX,
  FEEDBACK_TAGS_MAX,
  feedbackFormSchema,
  type FeedbackFormValues,
  feedbackTagLabels,
  feedbackTags,
} from "@/features/generation/schemas/generation.schema";
import type { CachedJob, FeedbackTag } from "@/features/generation/types/generation.types";
import { formatDate } from "@/lib/utils/format";

const ratings = [1, 2, 3, 4, 5] as const;

const initialValues = (feedback: CachedJob["feedback"]): FeedbackFormValues => ({
  rating: feedback?.rating ?? 0,
  tags: (feedback?.tags ?? []).filter((tag): tag is FeedbackTag =>
    (feedbackTags as readonly string[]).includes(tag),
  ),
  comment: feedback?.comment ?? "",
});

export function FeedbackWidget({ job }: { job: CachedJob }) {
  const submit = useSubmitFeedback(job.id);
  const previous = job.feedback ?? null;
  const form = useForm<FeedbackFormValues>({
    resolver: zodResolver(feedbackFormSchema),
    values: initialValues(previous),
  });
  const { control, formState, register } = form;
  const comment = useWatch({ control, name: "comment" });
  const onSubmit = form.handleSubmit(async (values) => {
    await submit.mutateAsync(values).catch(() => undefined);
  });
  const commentError = formState.errors.comment?.message;
  const ratingError = formState.errors.rating?.message;
  const tagsError = formState.errors.tags?.message;
  return (
    <section aria-labelledby="feedback-heading" className="space-y-4">
      <h2 id="feedback-heading" className="text-xl font-semibold">
        How was this video?
      </h2>
      {previous === null ? null : (
        <p className="text-sm text-subtle-foreground">
          {`You rated this video ${String(previous.rating)} out of ${String(FEEDBACK_RATING_MAX)} on ${formatDate(previous.updatedAt)}. You can change your feedback below.`}
        </p>
      )}
      <form
        noValidate
        aria-label="Video feedback"
        className="grid gap-5"
        onSubmit={(event) => {
          void onSubmit(event);
        }}
      >
        <Controller
          control={control}
          name="rating"
          render={({ field }) => (
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Rating</legend>
              <div className="flex gap-1">
                {ratings.map((value) => (
                  <label key={value} className="cursor-pointer">
                    <input
                      type="radio"
                      name="feedback-rating"
                      value={value}
                      checked={field.value === value}
                      className="peer sr-only"
                      onChange={() => {
                        field.onChange(value);
                      }}
                    />
                    <span className="sr-only">{`${String(value)} out of ${String(FEEDBACK_RATING_MAX)}`}</span>
                    <StarIcon
                      aria-hidden="true"
                      className={`size-7 rounded-sm peer-focus-visible:ring-[3px] peer-focus-visible:ring-ring ${
                        field.value >= value ? "fill-primary text-primary" : "text-muted-foreground"
                      }`}
                    />
                  </label>
                ))}
              </div>
              {ratingError ? (
                <p role="alert" className="text-sm text-destructive">
                  {ratingError}
                </p>
              ) : null}
            </fieldset>
          )}
        />
        <Controller
          control={control}
          name="tags"
          render={({ field }) => (
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">What stood out? (optional)</legend>
              <ul className="flex flex-wrap gap-2">
                {feedbackTags.map((tag) => {
                  const selected = field.value.includes(tag);
                  return (
                    <li key={tag}>
                      <button
                        type="button"
                        aria-pressed={selected}
                        disabled={!selected && field.value.length >= FEEDBACK_TAGS_MAX}
                        className="rounded-full border bg-surface px-3 py-1 text-xs outline-none hover:bg-elevated focus-visible:ring-[3px] focus-visible:ring-ring disabled:opacity-50 aria-pressed:border-ring aria-pressed:bg-elevated"
                        onClick={() => {
                          field.onChange(
                            selected
                              ? field.value.filter((item) => item !== tag)
                              : [...field.value, tag],
                          );
                        }}
                      >
                        {feedbackTagLabels[tag]}
                      </button>
                    </li>
                  );
                })}
              </ul>
              {tagsError ? (
                <p role="alert" className="text-sm text-destructive">
                  {tagsError}
                </p>
              ) : null}
            </fieldset>
          )}
        />
        <div className="space-y-2">
          <Label htmlFor="feedback-comment">Comment (optional)</Label>
          <Textarea
            id="feedback-comment"
            rows={3}
            aria-invalid={commentError !== undefined}
            aria-describedby="feedback-comment-count"
            {...register("comment")}
          />
          <p id="feedback-comment-count" className="text-xs text-muted-foreground">
            {`${String(comment.length)} / ${String(FEEDBACK_COMMENT_MAX_CHARS)} characters`}
          </p>
          {commentError ? (
            <p role="alert" className="text-sm text-destructive">
              {commentError}
            </p>
          ) : null}
        </div>
        {submit.error ? (
          <p role="alert" className="text-sm text-destructive">
            {generationErrorMessage(submit.error)}
          </p>
        ) : null}
        {submit.isSuccess && !formState.isDirty ? (
          <p role="status" className="text-sm text-success">
            Thanks, your feedback was saved.
          </p>
        ) : null}
        <div>
          <Button type="submit" disabled={submit.isPending} aria-busy={submit.isPending}>
            {submit.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            {previous === null ? "Send feedback" : "Update feedback"}
          </Button>
        </div>
      </form>
    </section>
  );
}
