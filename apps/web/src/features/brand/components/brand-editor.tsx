"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, SaveIcon, StarIcon } from "lucide-react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { type Control, Controller, useForm, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { BrandPreview } from "@/features/brand/components/brand-preview";
import { BrandRenderPreviewPanel } from "@/features/brand/components/brand-render-preview";
import {
  CaptionSection,
  EndCardSection,
  IdentitySection,
  IntroSection,
  WatermarkSection,
  WordsSection,
} from "@/features/brand/components/brand-sections";
import { FontPicker, FontPickerSkeleton } from "@/features/brand/components/font-picker";
import { LogoSection } from "@/features/brand/components/logo-section";
import { PaletteSection } from "@/features/brand/components/palette-section";
import { PronunciationsSection } from "@/features/brand/components/pronunciations-section";
import { checkCaptionStyle, checkPalette } from "@/features/brand/contrast";
import { brandErrorMessage } from "@/features/brand/errors";
import { useBrandFonts } from "@/features/brand/hooks/use-brand-fonts";
import {
  useBrandProfile,
  useCreateBrandProfile,
  useSetDefaultBrandProfile,
  useUpdateBrandProfile,
} from "@/features/brand/hooks/use-brand-profiles";
import {
  brandFormSchema,
  type BrandFormValues,
  type BrandLimits,
  buildCreateProfileRequest,
  buildUpdateProfileRequest,
  DEFAULT_LOGO_MAX_BYTES,
  DEFAULT_MAX_BANNED_WORDS,
  DEFAULT_MAX_PRONUNCIATIONS,
  defaultBrandForm,
  profileToForm,
} from "@/features/brand/schemas/brand.schema";
import type { BrandFont, BrandProfile } from "@/features/brand/types/brand.types";
import { usePublicSettings } from "@/features/platform/hooks/use-flags";
import { ApiError } from "@/lib/api/api-error";

interface EditorSettings {
  limits: BrandLimits;
  languages: readonly string[];
  logoMaxBytes: number;
}

const settingNumber = (value: unknown, fallback: number): number =>
  typeof value === "number" && Number.isFinite(value) ? value : fallback;

const settingLanguages = (value: unknown): readonly string[] =>
  Array.isArray(value) && value.length > 0 && value.every((item) => typeof item === "string")
    ? value
    : ["en"];

function LivePreview({
  control,
  logoUrl,
}: {
  control: Control<BrandFormValues>;
  logoUrl: string | null;
}) {
  const [palette, headingFont, bodyFont, captionStyle, watermark, intro, endCard] = useWatch({
    control,
    name: ["palette", "headingFont", "bodyFont", "captionStyle", "watermark", "intro", "endCard"],
  });
  return (
    <BrandPreview
      values={{ palette, headingFont, bodyFont, captionStyle, watermark, intro, endCard }}
      logoUrl={logoUrl}
    />
  );
}

interface BrandEditorProps {
  profile: BrandProfile | null;
  fonts: readonly BrandFont[];
  settings: EditorSettings;
}

export function BrandEditor({ profile, fonts, settings }: BrandEditorProps) {
  const router = useRouter();
  const create = useCreateBrandProfile();
  const update = useUpdateBrandProfile(profile?.id ?? "");
  const makeDefault = useSetDefaultBrandProfile();
  const [problem, setProblem] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const form = useForm<BrandFormValues>({
    resolver: zodResolver(brandFormSchema(settings.limits)),
    defaultValues: profile === null ? defaultBrandForm() : profileToForm(profile),
  });
  const { control, formState } = form;
  const language = useWatch({ control, name: "language" });
  const hasLogo = profile?.logo !== null && profile?.logo !== undefined;
  const logoUrl = profile?.logo?.thumbnailUrl ?? null;
  const saving = create.isPending || update.isPending;
  const failure = create.error ?? update.error;
  const showDevanagari = language.startsWith("hi") || language.startsWith("mr");

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    const lowContrast = [
      ...checkPalette(values.palette),
      ...checkCaptionStyle(values.captionStyle),
    ].some((check) => !check.passes);
    if (lowContrast) {
      setProblem("Fix the colours with low contrast before saving.");
      return;
    }
    if (!hasLogo && (values.intro.enabled || values.watermark.enabled)) {
      setProblem("Add a logo before you turn on the logo intro or the watermark.");
      return;
    }
    if (profile === null) {
      try {
        const created = await create.mutateAsync(buildCreateProfileRequest(values, false));
        router.push(`/brand/${created.id}` as Route);
      } catch {
        return;
      }
      return;
    }
    const request = buildUpdateProfileRequest(values, profile);
    if (request === null) {
      setAnnouncement("There are no changes to save.");
      return;
    }
    try {
      const saved = await update.mutateAsync(request);
      form.reset(profileToForm(saved));
      setAnnouncement("Brand profile saved.");
    } catch {
      return;
    }
  });

  const fieldErrors = failure === null ? [] : ApiError.from(failure).fieldErrors;
  return (
    <form
      noValidate
      aria-label={profile === null ? "New brand profile" : `Edit ${profile.name}`}
      className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_22rem]"
      onSubmit={(event) => {
        void onSubmit(event);
      }}
    >
      <p role="status" aria-live="polite" className="sr-only">
        {announcement}
      </p>
      <div className="space-y-10">
        {profile === null ? null : (
          <div className="flex flex-wrap items-center gap-3">
            {profile.isDefault ? (
              <p className="flex items-center gap-2 text-sm text-subtle-foreground">
                <StarIcon aria-hidden="true" className="size-4" /> This is your default brand
                profile.
              </p>
            ) : (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={makeDefault.isPending}
                onClick={() => {
                  makeDefault.mutate(profile.id);
                }}
              >
                <StarIcon aria-hidden="true" /> Make default
              </Button>
            )}
            {makeDefault.isError ? (
              <p role="alert" className="text-sm text-destructive">
                {brandErrorMessage(makeDefault.error)}
              </p>
            ) : null}
          </div>
        )}
        <IdentitySection form={form} languages={settings.languages} />
        <PaletteSection form={form} profileId={profile?.id ?? null} hasLogo={hasLogo} />
        <section aria-labelledby="brand-fonts-heading" className="space-y-4">
          <h2 id="brand-fonts-heading" className="text-lg font-semibold">
            Fonts
          </h2>
          <Controller
            control={control}
            name="headingFont"
            render={({ field }) => (
              <FontPicker
                legend="Heading font"
                fonts={fonts}
                value={field.value}
                onChange={field.onChange}
                weight={700}
                showDevanagari={showDevanagari}
                error={formState.errors.headingFont?.message}
              />
            )}
          />
          <Controller
            control={control}
            name="bodyFont"
            render={({ field }) => (
              <FontPicker
                legend="Body font"
                fonts={fonts}
                value={field.value}
                onChange={field.onChange}
                weight={400}
                showDevanagari={showDevanagari}
                error={formState.errors.bodyFont?.message}
              />
            )}
          />
        </section>
        <LogoSection profile={profile} maxBytes={settings.logoMaxBytes} />
        <IntroSection form={form} hasLogo={hasLogo} />
        <WatermarkSection form={form} hasLogo={hasLogo} />
        <CaptionSection form={form} fonts={fonts} />
        <EndCardSection form={form} />
        <WordsSection form={form} maxBannedWords={settings.limits.maxBannedWords} />
        <PronunciationsSection form={form} maxEntries={settings.limits.maxPronunciations} />
        {problem === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {problem}
          </p>
        )}
        {failure === null ? null : (
          <div role="alert" className="space-y-1 rounded-lg border border-destructive p-3 text-sm">
            <p className="text-destructive">{brandErrorMessage(failure)}</p>
            {fieldErrors.length > 0 ? (
              <ul className="list-inside list-disc text-subtle-foreground">
                {fieldErrors.map((error) => (
                  <li key={`${error.field}-${error.message}`}>{error.message}</li>
                ))}
              </ul>
            ) : null}
          </div>
        )}
        <Button type="submit" disabled={saving} aria-busy={saving}>
          {saving ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : (
            <SaveIcon aria-hidden="true" />
          )}
          {profile === null ? "Create profile" : "Save changes"}
        </Button>
      </div>
      <aside className="space-y-8 lg:sticky lg:top-6 lg:self-start">
        <LivePreview control={control} logoUrl={logoUrl} />
        {profile === null ? null : <BrandRenderPreviewPanel profileId={profile.id} />}
      </aside>
    </form>
  );
}

function EditorLoading() {
  return (
    <div role="status" aria-label="Loading the brand editor" className="space-y-4">
      <Skeleton className="h-24 w-full" />
      <FontPickerSkeleton />
    </div>
  );
}

export function BrandEditorLoader({ profileId }: { profileId: string | null }) {
  const fonts = useBrandFonts();
  const settings = usePublicSettings();
  const profile = useBrandProfile(profileId);
  const waitingForProfile = profileId !== null && profile.isPending;
  if (fonts.isPending || settings.isPending || waitingForProfile) {
    return <EditorLoading />;
  }
  if (profileId !== null && profile.isError) {
    return (
      <div role="alert" className="space-y-2">
        <p className="text-sm text-destructive">{brandErrorMessage(profile.error)}</p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            void profile.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  if (fonts.isError) {
    return (
      <div role="alert" className="space-y-2">
        <p className="text-sm text-destructive">The font library could not be loaded.</p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            void fonts.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  const values = settings.data?.settings ?? {};
  const editorSettings: EditorSettings = {
    limits: {
      maxBannedWords: settingNumber(values["brand.max_banned_words"], DEFAULT_MAX_BANNED_WORDS),
      maxPronunciations: settingNumber(
        values["brand.max_pronunciations"],
        DEFAULT_MAX_PRONUNCIATIONS,
      ),
    },
    languages: settingLanguages(values["preferences.languages"]),
    logoMaxBytes: settingNumber(values["brand.logo_max_bytes"], DEFAULT_LOGO_MAX_BYTES),
  };
  const current = profileId === null ? null : (profile.data ?? null);
  return (
    <BrandEditor
      key={current?.id ?? "new"}
      profile={current}
      fonts={fonts.data.items}
      settings={editorSettings}
    />
  );
}
