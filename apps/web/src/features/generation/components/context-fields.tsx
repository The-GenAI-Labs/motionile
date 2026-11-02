"use client";

import { Controller, type UseFormReturn, useWatch } from "react-hook-form";

import { SwitchRow } from "@/features/generation/components/create-options";
import { PinnedSkillsPicker } from "@/features/generation/components/pinned-skills-picker";
import { SourcePicker } from "@/features/generation/components/source-picker";
import { WebSearchField } from "@/features/generation/components/web-search-field";
import {
  canShowSourcesCard,
  type CreateJobFormValues,
} from "@/features/generation/schemas/generation.schema";

interface ContextFieldsProps {
  form: UseFormReturn<CreateJobFormValues>;
  webSearchCredits: number | null;
  pinnedError: string | null;
  failingSkillId: string | null;
  sourcesError: string | null;
}

export function ContextFields({
  form,
  webSearchCredits,
  pinnedError,
  failingSkillId,
  sourcesError,
}: ContextFieldsProps) {
  const { control, formState } = form;
  const [sourceIds, webSearch] = useWatch({ control, name: ["sourceIds", "webSearch"] });
  const cardAvailable = canShowSourcesCard({ sourceIds, webSearch });
  return (
    <div className="space-y-8">
      <Controller
        control={control}
        name="sourceIds"
        render={({ field }) => (
          <SourcePicker
            value={field.value}
            onChange={field.onChange}
            error={sourcesError ?? formState.errors.sourceIds?.message}
          />
        )}
      />
      <Controller
        control={control}
        name="webSearch"
        render={({ field }) => (
          <WebSearchField
            value={field.value}
            onChange={field.onChange}
            premiumCredits={webSearchCredits}
          />
        )}
      />
      <Controller
        control={control}
        name="showSourcesCard"
        render={({ field }) => (
          <SwitchRow
            id="create-sources-card"
            label="Add a sources card"
            description={
              cardAvailable
                ? "End the video with a scene that lists the sources it used."
                : "Choose a source or turn on web search to add a sources card."
            }
            checked={field.value && cardAvailable}
            disabled={!cardAvailable}
            onChange={field.onChange}
          />
        )}
      />
      <Controller
        control={control}
        name="pinnedSkills"
        render={({ field }) => (
          <PinnedSkillsPicker
            value={field.value}
            onChange={field.onChange}
            error={pinnedError ?? formState.errors.pinnedSkills?.message ?? null}
            failingSkillId={failingSkillId}
          />
        )}
      />
    </div>
  );
}
