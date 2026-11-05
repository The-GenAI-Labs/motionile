"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { DetailList, DetailSection } from "@/features/admin-billing/components/detail-section";
import { adminSkillsErrorMessage } from "@/features/admin-skills/errors";
import {
  usePublicSummary,
  useReviewPublicSummary,
} from "@/features/admin-skills/hooks/use-admin-skills";
import {
  PUBLIC_SUMMARY_MAX,
  publicSummaryFormSchema,
  type PublicSummaryFormValues,
} from "@/features/admin-skills/schemas/admin-skills.schema";
import type {
  PublicSummary,
  PublicSummaryRef,
} from "@/features/admin-skills/types/admin-skills.types";
import { formatDateTime } from "@/lib/utils/format";

function SummaryForm({
  summary,
  summaryRef,
}: {
  summary: PublicSummary;
  summaryRef: PublicSummaryRef;
}) {
  const review = useReviewPublicSummary(summaryRef);
  const [failure, setFailure] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const form = useForm<PublicSummaryFormValues>({
    resolver: zodResolver(publicSummaryFormSchema),
    defaultValues: { summaryMd: summary.summaryMd ?? "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    setSaved(false);
    try {
      await review.mutateAsync(values.summaryMd);
      setSaved(true);
    } catch (error) {
      setFailure(adminSkillsErrorMessage(error));
    }
  });
  return (
    <Form {...form}>
      <form
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <FormField
          control={form.control}
          name="summaryMd"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Public summary (Markdown)</FormLabel>
              <FormControl>
                <Textarea
                  rows={14}
                  maxLength={PUBLIC_SUMMARY_MAX}
                  className="font-mono text-xs"
                  {...field}
                />
              </FormControl>
              <FormDescription>
                Shown to MCP clients instead of the skill. Say what the skill is for and its
                high-level guidance; never paste its instructions or examples.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        {saved ? (
          <p role="status" className="text-sm">
            Saved and marked as reviewed.
          </p>
        ) : null}
        <div>
          <Button type="submit" disabled={review.isPending} aria-busy={review.isPending}>
            {review.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Save and approve
          </Button>
        </div>
      </form>
    </Form>
  );
}

export function PublicSummaryEditor({ summaryRef }: { summaryRef: PublicSummaryRef }) {
  const summary = usePublicSummary(summaryRef);
  if (summary.isPending) {
    return <Skeleton role="status" aria-label="Loading the public summary" className="h-72" />;
  }
  if (summary.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminSkillsErrorMessage(summary.error)}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void summary.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  const data = summary.data;
  return (
    <DetailSection title={`Public summary of version ${String(data.version)}`}>
      {data.reviewed ? (
        <Badge variant="success">Reviewed</Badge>
      ) : (
        <Badge variant="outline">Not reviewed yet</Badge>
      )}
      <DetailList
        items={[
          { label: "Skill", value: <span className="font-mono">{data.slug}</span> },
          {
            label: "Reviewed",
            value:
              data.reviewedAt === null
                ? "Never"
                : `${formatDateTime(data.reviewedAt)}${data.reviewedBy === null ? "" : ` by ${data.reviewedBy}`}`,
          },
        ]}
      />
      {data.summaryMd === null ? (
        <p className="text-sm text-muted-foreground">
          No summary was generated for this version yet. Write one below, or run the summary seed
          step.
        </p>
      ) : null}
      <SummaryForm summary={data} summaryRef={summaryRef} />
    </DetailSection>
  );
}
