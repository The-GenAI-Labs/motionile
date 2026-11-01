"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { POLL_INTERVAL_MS } from "@/features/generation/api/job-events.api";
import { explainFailure, generationErrorMessage } from "@/features/generation/errors";
import { useJob } from "@/features/generation/hooks/use-job";
import { useJobEstimate } from "@/features/generation/hooks/use-job-estimate";
import { useJobEvents } from "@/features/generation/hooks/use-job-events";
import { useJobConnection } from "@/features/generation/store/job-ui.store";
import { RenderPlayer } from "@/features/library/components/render-player";
import { jobStatusLabels } from "@/features/library/schemas/library.schema";
import { useTrySkill } from "@/features/skills/hooks/use-skills";
import {
  PREVIEW_SECONDS,
  TRY_QUERY_MAX_CHARS,
  tryFormSchema,
  type TryFormValues,
} from "@/features/skills/schemas/skills.schema";
import type { UserSkillDetail } from "@/features/skills/types/skills.types";
import { formatCredits } from "@/lib/utils/format";

const PREVIEW_ESTIMATE = {
  durationSeconds: PREVIEW_SECONDS,
  aspects: ["16:9"],
  voiceId: null,
  webSearch: "off",
} as const;

function PreviewRun({ jobId, onDone }: { jobId: string; onDone: () => void }) {
  const connection = useJobConnection(jobId);
  const query = useJob(jobId, { pollMs: connection === "polling" ? POLL_INTERVAL_MS : false });
  useJobEvents(jobId, { enabled: query.data !== undefined });
  const job = query.data;
  if (job === undefined) {
    return query.isError ? (
      <p role="alert" className="text-sm text-destructive">
        {generationErrorMessage(query.error)}
      </p>
    ) : (
      <p role="status" className="text-sm text-muted-foreground">
        Starting the preview
      </p>
    );
  }
  if (job.status === "completed") {
    return (
      <div className="space-y-3">
        {job.renderId === null ? (
          <p role="status" className="text-sm text-muted-foreground">
            The preview file is being prepared.
          </p>
        ) : (
          <RenderPlayer renderId={job.renderId} title={`Preview of ${job.query}`} />
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="outline" size="sm" onClick={onDone}>
            Try another question
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link href={`/jobs/${job.id}`}>Open the video page</Link>
          </Button>
        </div>
      </div>
    );
  }
  if (job.status === "failed" || job.status === "cancelled") {
    const failure = explainFailure(job.status, job.errorCode, job.errorTitle, job.errorMessage);
    return (
      <div role="alert" className="space-y-3 text-sm">
        <p className="font-medium text-destructive">{failure.title}</p>
        <p className="text-subtle-foreground">{failure.message}</p>
        <Button type="button" variant="outline" size="sm" onClick={onDone}>
          Try again
        </Button>
      </div>
    );
  }
  return (
    <p role="status" aria-live="polite" className="flex items-center gap-2 text-sm">
      <Loader2Icon aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />
      {`Making the preview: ${jobStatusLabels[job.status]}`}
    </p>
  );
}

function TryForm({
  skillId,
  previewCredits,
  affordable,
  onStarted,
}: {
  skillId: string;
  previewCredits: number | null;
  affordable: boolean;
  onStarted: (jobId: string) => void;
}) {
  const attempt = useTrySkill(skillId);
  const form = useForm<TryFormValues>({
    resolver: zodResolver(tryFormSchema),
    defaultValues: { query: "" },
  });
  const { formState, register } = form;
  const queryError = formState.errors.query?.message;
  const submit = form.handleSubmit(async (values) => {
    const job = await attempt.submit({ query: values.query });
    if (job !== null) {
      onStarted(job.id);
    }
  });
  return (
    <form
      noValidate
      aria-label="Try this skill"
      className="space-y-3"
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <div className="space-y-2">
        <Label htmlFor="try-query">What should the preview explain?</Label>
        <Textarea
          id="try-query"
          rows={3}
          maxLength={TRY_QUERY_MAX_CHARS}
          aria-invalid={queryError !== undefined}
          aria-describedby={queryError ? "try-query-error" : undefined}
          {...register("query")}
        />
        {queryError ? (
          <p id="try-query-error" role="alert" className="text-sm text-destructive">
            {queryError}
          </p>
        ) : null}
      </div>
      <p className="text-xs text-muted-foreground">
        {previewCredits === null
          ? `A preview is a ${String(PREVIEW_SECONDS)} second video made with only this skill.`
          : `A preview is a ${String(PREVIEW_SECONDS)} second video made with only this skill. It costs ${formatCredits(previewCredits)} credits.`}
      </p>
      {attempt.error ? (
        <p role="alert" className="text-sm text-destructive">
          {generationErrorMessage(attempt.error)}
        </p>
      ) : null}
      {affordable ? (
        <Button type="submit" disabled={attempt.isSubmitting} aria-busy={attempt.isSubmitting}>
          {attempt.isSubmitting ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : null}
          Try this skill
        </Button>
      ) : (
        <Button asChild>
          <Link href="/billing/credits">Buy credits to try this skill</Link>
        </Button>
      )}
    </form>
  );
}

export function SkillTryPanel({ skill }: { skill: UserSkillDetail }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const estimate = useJobEstimate(PREVIEW_ESTIMATE);
  const previewCredits = estimate.estimate?.parameters.previewCredits ?? null;
  const affordable =
    estimate.estimate === undefined ||
    previewCredits === null ||
    estimate.estimate.availableCredits >= previewCredits;
  const ready = skill.currentVersion !== null && skill.enabled;
  return (
    <section aria-labelledby="try-heading" className="space-y-4">
      <h2 id="try-heading" className="text-xl font-semibold">
        Try it
      </h2>
      {!ready ? (
        <p className="text-sm text-subtle-foreground">
          {skill.currentVersion === null
            ? "You can try this skill once a version passes the safety scan."
            : "Turn this skill on to try it."}
        </p>
      ) : jobId === null ? (
        <TryForm
          skillId={skill.id}
          previewCredits={previewCredits}
          affordable={affordable}
          onStarted={setJobId}
        />
      ) : (
        <PreviewRun
          jobId={jobId}
          onDone={() => {
            setJobId(null);
          }}
        />
      )}
    </section>
  );
}
