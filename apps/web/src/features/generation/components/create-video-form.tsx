"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { AspectField } from "@/features/generation/components/aspect-field";
import { BrandSelect } from "@/features/generation/components/brand-select";
import { ContextFields } from "@/features/generation/components/context-fields";
import { CreateOptions } from "@/features/generation/components/create-options";
import { DurationField } from "@/features/generation/components/duration-field";
import { EstimatePanel } from "@/features/generation/components/estimate-panel";
import { LazyFormatFields } from "@/features/generation/components/lazy-format-fields";
import { LazyVideoTypePicker } from "@/features/generation/components/lazy-video-type-picker";
import {
  MediaOptionField,
  type MediaSwitches,
} from "@/features/generation/components/media-option-field";
import { MemoryIndicator } from "@/features/generation/components/memory-indicator";
import { StylePicker } from "@/features/generation/components/style-picker";
import { type SelectedTopic, TopicField } from "@/features/generation/components/topic-field";
import { VoiceField } from "@/features/generation/components/voice-field";
import {
  generationErrorMessage,
  isSourceFailure,
  pinnedSkillsFailure,
} from "@/features/generation/errors";
import { useCreateJob } from "@/features/generation/hooks/use-create-job";
import { durationRangeOf, findFormat, useFormats } from "@/features/generation/hooks/use-formats";
import { useJobEstimate } from "@/features/generation/hooks/use-job-estimate";
import { useStyles } from "@/features/generation/hooks/use-styles";
import { useTopicReference } from "@/features/generation/hooks/use-topic-reference";
import {
  emptyFormatFieldsDraft,
  formatFieldServerMessages,
  readyFormatFields,
} from "@/features/generation/schemas/format-fields.schema";
import {
  ALL_ASPECTS,
  BRAND_DEFAULT,
  createJobFormSchema,
  type CreateJobFormValues,
  DEFAULT_DURATION_SECONDS,
  DEFAULT_MEDIA_OPTION,
  DEFAULT_STYLE_SLUG,
  DEFAULT_VIDEO_TYPE,
  DEFAULT_WEB_SEARCH_MODE,
  DURATION_MAX_SECONDS,
  DURATION_MIN_SECONDS,
  DURATION_STEP_SECONDS,
  pinnedStyleOf,
} from "@/features/generation/schemas/generation.schema";
import type {
  Aspect,
  StyleOption,
  VideoFormat,
} from "@/features/generation/types/generation.types";
import { usePublicSettings } from "@/features/platform/hooks/use-flags";
import { useUserPreferences } from "@/features/users/hooks/use-user-settings";
import { ApiError } from "@/lib/api/api-error";

const stringList = (value: unknown, fallback: readonly string[]): readonly string[] =>
  Array.isArray(value) && value.length > 0 && value.every((item) => typeof item === "string")
    ? value
    : fallback;

const clampDuration = (
  seconds: number,
  min: number = DURATION_MIN_SECONDS,
  max: number = DURATION_MAX_SECONDS,
): number => {
  const stepped = Math.round(seconds / DURATION_STEP_SECONDS) * DURATION_STEP_SECONDS;
  return Math.min(max, Math.max(min, stepped));
};

const settingFlag = (value: unknown): boolean => (typeof value === "boolean" ? value : true);

const PLACED_CODES: ReadonlySet<string> = new Set([
  "format_unavailable",
  "format_duration_not_allowed",
  "format_fields_invalid",
  "brand_profile_not_found",
]);

const pickStyle = (
  styles: readonly StyleOption[],
  preferred: string | null | undefined,
): string => {
  const slugs = styles.map((style) => style.slug);
  if (preferred !== undefined && preferred !== null && slugs.includes(preferred)) {
    return preferred;
  }
  return slugs.includes(DEFAULT_STYLE_SLUG) ? DEFAULT_STYLE_SLUG : (slugs[0] ?? DEFAULT_STYLE_SLUG);
};

interface FormBodyProps {
  defaults: CreateJobFormValues;
  languages: readonly string[];
  aspects: readonly Aspect[];
  notice: string | null;
  switches: MediaSwitches;
}

function CreateVideoFormBody({ defaults, languages, aspects, notice, switches }: FormBodyProps) {
  const router = useRouter();
  const styles = useStyles();
  const formats = useFormats();
  const create = useCreateJob();
  const [topic, setTopic] = useState<SelectedTopic | null>(
    defaults.topicId === null
      ? null
      : { id: defaults.topicId, title: defaults.topicTitle, suggestedDurationSeconds: null },
  );
  const form = useForm<CreateJobFormValues>({
    resolver: zodResolver(createJobFormSchema),
    defaultValues: defaults,
  });
  const { control, formState, setValue } = form;
  const [
    query,
    durationSeconds,
    selectedAspects,
    voiceId,
    webSearch,
    pinnedSkills,
    videoType,
    fieldsKind,
    formatFields,
    brand,
    media,
  ] = useWatch({
    control,
    name: [
      "query",
      "durationSeconds",
      "aspects",
      "voiceId",
      "webSearch",
      "pinnedSkills",
      "videoType",
      "fieldsKind",
      "formatFields",
      "brand",
      "media",
    ],
  });
  const selectedFormat = findFormat(formats.formats, videoType);
  const range = durationRangeOf(selectedFormat);
  const readyFields = readyFormatFields(fieldsKind, formatFields);
  const fieldsReady = fieldsKind === "none" || readyFields !== null;
  const estimate = useJobEstimate(
    {
      durationSeconds,
      aspects: selectedAspects,
      voiceId,
      webSearch,
      videoType,
      media,
      brand,
      formatFields: readyFields,
    },
    fieldsReady,
  );
  const unaffordable = estimate.estimate?.affordable === false;
  const pinnedFailure = pinnedSkillsFailure(create.error);
  const pinnedStyle = pinnedStyleOf({ pinnedSkills });
  const failure = create.error === null ? null : ApiError.from(create.error);
  const placedMessage = (code: string): string | null =>
    failure?.code === code ? generationErrorMessage(failure) : null;
  const fieldServerMessages =
    failure?.code === "format_fields_invalid" ? formatFieldServerMessages(failure.fieldErrors) : [];
  const generalFailure =
    failure !== null &&
    pinnedFailure === null &&
    !isSourceFailure(failure) &&
    !PLACED_CODES.has(failure.code);
  const imageCredits = estimate.estimate?.parameters.generatedImageCredits ?? null;

  const chooseFormat = (format: VideoFormat) => {
    setValue("videoType", format.slug, { shouldDirty: true });
    setValue("fieldsKind", format.fieldsKind, { shouldValidate: formState.isSubmitted });
    const next = durationRangeOf(format);
    if (next !== null) {
      setValue("durationSeconds", clampDuration(durationSeconds, next.min, next.max));
    }
    const preferred = format.defaultAspects.filter((aspect) => aspects.includes(aspect));
    if (preferred.length > 0) {
      setValue("aspects", preferred, { shouldValidate: formState.isSubmitted });
    }
  };

  const selectTopic = (next: SelectedTopic) => {
    setTopic(next);
    setValue("topicId", next.id, { shouldValidate: true });
    setValue("topicTitle", next.title);
    if (next.suggestedDurationSeconds !== null) {
      setValue("durationSeconds", clampDuration(next.suggestedDurationSeconds));
    }
  };
  const clearTopic = () => {
    setTopic(null);
    setValue("topicId", null);
    setValue("topicTitle", null);
  };

  const onSubmit = form.handleSubmit(async (values) => {
    const job = await create.submit(values);
    if (job !== null) {
      router.push(`/jobs/${job.id}` as Route);
    }
  });

  return (
    <form
      noValidate
      aria-label="Create a video"
      className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_20rem]"
      onSubmit={(event) => {
        void onSubmit(event);
      }}
    >
      <div className="space-y-8">
        <TopicField
          query={query}
          onQueryChange={(next) => {
            setValue("query", next, { shouldValidate: formState.isSubmitted });
          }}
          topic={topic}
          onSelect={selectTopic}
          onClear={clearTopic}
          notice={notice}
          error={formState.errors.query?.message}
        />
        <LazyVideoTypePicker
          formats={formats.formats}
          isPending={formats.isPending}
          isError={formats.isError}
          value={videoType}
          onChange={chooseFormat}
          onRetry={() => {
            void formats.refetch();
          }}
          error={placedMessage("format_unavailable")}
        />
        {fieldsKind === "none" ? null : (
          <LazyFormatFields form={form} kind={fieldsKind} serverMessages={fieldServerMessages} />
        )}
        <Controller
          control={control}
          name="durationSeconds"
          render={({ field }) => (
            <DurationField
              value={field.value}
              onChange={field.onChange}
              min={range?.min ?? DURATION_MIN_SECONDS}
              max={range?.max ?? DURATION_MAX_SECONDS}
              presets={selectedFormat?.durationPresetsS ?? []}
              error={placedMessage("format_duration_not_allowed")}
            />
          )}
        />
        <Controller
          control={control}
          name="aspects"
          render={({ field }) => (
            <AspectField
              value={field.value}
              allowed={aspects}
              onChange={field.onChange}
              error={formState.errors.aspects?.message}
            />
          )}
        />
        <Controller
          control={control}
          name="style"
          render={({ field }) => (
            <StylePicker
              styles={styles.data}
              isLoading={styles.isPending}
              isError={styles.isError}
              value={field.value}
              onChange={field.onChange}
              error={formState.errors.style?.message}
            />
          )}
        />
        {pinnedStyle === null ? null : (
          <p role="status" className="text-sm text-subtle-foreground">
            {`Your pinned style skill ${pinnedStyle} is used instead of the style above.`}
          </p>
        )}
        <Controller
          control={control}
          name="brand"
          render={({ field }) => (
            <BrandSelect
              value={field.value}
              onChange={field.onChange}
              error={placedMessage("brand_profile_not_found")}
            />
          )}
        />
        <Controller
          control={control}
          name="voiceId"
          render={({ field }) => (
            <VoiceField
              value={field.value}
              onChange={field.onChange}
              clonedPremium={estimate.estimate?.parameters.clonedVoicePremium ?? null}
            />
          )}
        />
        <Controller
          control={control}
          name="media"
          render={({ field }) => (
            <MediaOptionField
              value={field.value}
              onChange={field.onChange}
              imageCredits={imageCredits}
              switches={switches}
            />
          )}
        />
        <CreateOptions form={form} languages={languages} />
        <ContextFields
          form={form}
          webSearchCredits={estimate.estimate?.parameters.webSearchCredits ?? null}
          pinnedError={pinnedFailure === null ? null : generationErrorMessage(create.error)}
          failingSkillId={pinnedFailure?.skillId ?? null}
          sourcesError={isSourceFailure(create.error) ? generationErrorMessage(create.error) : null}
        />
      </div>
      <aside className="space-y-4 lg:sticky lg:top-6 lg:self-start">
        <MemoryIndicator />
        <EstimatePanel
          estimate={estimate}
          waitingMessage="Fill in the details for this video type to see the cost."
        />
        {generalFailure ? (
          <p role="alert" className="text-sm text-destructive">
            {generationErrorMessage(failure)}
          </p>
        ) : null}
        {unaffordable ? (
          <Button asChild className="w-full">
            <Link href="/billing/credits">Buy credits to continue</Link>
          </Button>
        ) : (
          <Button
            type="submit"
            className="w-full"
            disabled={create.isSubmitting}
            aria-busy={create.isSubmitting}
          >
            {create.isSubmitting ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Create video
          </Button>
        )}
      </aside>
    </form>
  );
}

interface CreateVideoFormProps {
  topicReference: string | null;
  initialQuery: string;
}

export function CreateVideoForm({ topicReference, initialQuery }: CreateVideoFormProps) {
  const preferences = useUserPreferences();
  const settings = usePublicSettings();
  const styles = useStyles();
  const topic = useTopicReference(topicReference);
  const loading =
    preferences.isPending ||
    settings.isPending ||
    styles.isPending ||
    (topicReference !== null && topic.isPending);
  if (loading) {
    return (
      <div role="status" aria-label="Loading the form" className="space-y-4">
        <Skeleton className="h-28 w-full" />
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  const values = settings.data?.settings ?? {};
  const languages = stringList(values["preferences.languages"], ["en"]);
  const allowedAspects = stringList(values["preferences.aspects"], ALL_ASPECTS).filter(
    (item): item is Aspect => (ALL_ASPECTS as readonly string[]).includes(item),
  );
  const aspects = allowedAspects.length > 0 ? allowedAspects : [...ALL_ASPECTS];
  const preferredLanguage = preferences.data?.language;
  const preferredAspect = preferences.data?.defaultAspect;
  const resolved = topic.data ?? null;
  const suggested = resolved?.suggestedDurationSeconds ?? null;
  const defaults: CreateJobFormValues = {
    topicId: resolved?.id ?? null,
    topicTitle: resolved?.title ?? null,
    query: initialQuery,
    durationSeconds: suggested === null ? DEFAULT_DURATION_SECONDS : clampDuration(suggested),
    aspects: [aspects.find((item) => item === preferredAspect) ?? aspects[0] ?? "16:9"],
    style: pickStyle(styles.data ?? [], preferences.data?.defaultStyle),
    voiceId: null,
    language:
      preferredLanguage !== undefined && languages.includes(preferredLanguage)
        ? preferredLanguage
        : (languages[0] ?? "en"),
    reviewStoryboard: false,
    subtitles: preferences.data?.captionsEnabled ?? true,
    burnInSubtitles: false,
    sourceIds: [],
    webSearch: preferences.data?.webSearchDefault ?? DEFAULT_WEB_SEARCH_MODE,
    pinnedSkills: [],
    showSourcesCard: false,
    videoType: DEFAULT_VIDEO_TYPE,
    fieldsKind: "none",
    formatFields: emptyFormatFieldsDraft(),
    brand: BRAND_DEFAULT,
    media: DEFAULT_MEDIA_OPTION,
  };
  const switches: MediaSwitches = {
    mediaEnabled: settingFlag(values["media.enabled"]),
    generationEnabled: settingFlag(values["media.generation_enabled"]),
    stockEnabled: settingFlag(values["media.stock_enabled"]),
  };
  const notice =
    topicReference !== null && topic.isSuccess && resolved === null
      ? "That topic could not be found. Describe what you want explained instead."
      : null;
  return (
    <CreateVideoFormBody
      defaults={defaults}
      languages={languages}
      aspects={aspects}
      notice={notice}
      switches={switches}
    />
  );
}
