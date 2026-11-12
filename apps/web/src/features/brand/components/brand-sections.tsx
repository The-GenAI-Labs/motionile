"use client";

import type { ReactNode } from "react";
import { Controller, type UseFormReturn, useWatch } from "react-hook-form";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { ColorField } from "@/features/brand/components/palette-section";
import {
  type BrandFormValues,
  MAX_HASHTAGS,
  toneLabels,
  watermarkPositionLabels,
} from "@/features/brand/schemas/brand.schema";
import type { BrandFont } from "@/features/brand/types/brand.types";

type BrandForm = UseFormReturn<BrandFormValues>;

const languageName = (code: string): string => {
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
};

function Field({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  error?: string | undefined;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint === undefined ? null : <p className="text-xs text-muted-foreground">{hint}</p>}
      {error === undefined ? null : (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

function ToggleRow({
  id,
  label,
  description,
  checked,
  disabled = false,
  onChange,
}: {
  id: string;
  label: string;
  description: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <div className="flex items-start gap-3">
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={onChange} />
      <div className="space-y-1">
        <Label htmlFor={id}>{label}</Label>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>
    </div>
  );
}

export function IdentitySection({
  form,
  languages,
}: {
  form: BrandForm;
  languages: readonly string[];
}) {
  const { register, formState, control } = form;
  const errors = formState.errors;
  const tone = useWatch({ control, name: "tonePreset" });
  return (
    <section aria-labelledby="brand-identity-heading" className="space-y-4">
      <h2 id="brand-identity-heading" className="text-lg font-semibold">
        Identity
      </h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="brand-name" label="Profile name" error={errors.name?.message}>
          <Input id="brand-name" aria-invalid={errors.name !== undefined} {...register("name")} />
        </Field>
        <Field id="brand-language" label="Language" error={errors.language?.message}>
          <NativeSelect id="brand-language" {...register("language")}>
            {languages.map((code) => (
              <option key={code} value={code}>
                {languageName(code)}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field
          id="brand-niche"
          label="Niche (optional)"
          hint="For example personal finance for students."
          error={errors.niche?.message}
        >
          <Input
            id="brand-niche"
            aria-invalid={errors.niche !== undefined}
            {...register("niche")}
          />
        </Field>
        <Field
          id="brand-audience"
          label="Audience (optional)"
          hint="Who watches your videos."
          error={errors.audience?.message}
        >
          <Input
            id="brand-audience"
            aria-invalid={errors.audience !== undefined}
            {...register("audience")}
          />
        </Field>
        <Field id="brand-tone" label="Tone">
          <NativeSelect id="brand-tone" {...register("tonePreset")}>
            {Object.entries(toneLabels).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field
          id="brand-tone-notes"
          label={tone === "custom" ? "Describe the tone" : "Tone notes (optional)"}
          error={errors.toneNotes?.message}
        >
          <Textarea
            id="brand-tone-notes"
            rows={2}
            aria-invalid={errors.toneNotes !== undefined}
            {...register("toneNotes")}
          />
        </Field>
      </div>
    </section>
  );
}

export function IntroSection({ form, hasLogo }: { form: BrandForm; hasLogo: boolean }) {
  const { control, register } = form;
  return (
    <section aria-labelledby="brand-intro-heading" className="space-y-4">
      <h2 id="brand-intro-heading" className="text-lg font-semibold">
        Logo intro
      </h2>
      <Controller
        control={control}
        name="intro.enabled"
        render={({ field }) => (
          <ToggleRow
            id="brand-intro-enabled"
            label="Open videos with a logo reveal"
            description={
              hasLogo
                ? "A short animation of your logo before the first scene. Intro seconds are not charged."
                : "Add a logo to turn on the intro."
            }
            checked={field.value}
            disabled={!hasLogo && !field.value}
            onChange={field.onChange}
          />
        )}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="brand-intro-motion" label="Intro motion">
          <NativeSelect id="brand-intro-motion" {...register("intro.motion")}>
            <option value="fade">Fade in</option>
            <option value="scale">Grow in</option>
            <option value="slide">Slide up</option>
          </NativeSelect>
        </Field>
        <Field id="brand-intro-duration" label="Intro length">
          <NativeSelect
            id="brand-intro-duration"
            {...register("intro.durationMs", { valueAsNumber: true })}
          >
            <option value={1000}>1 second</option>
            <option value={2000}>2 seconds</option>
            <option value={3000}>3 seconds</option>
          </NativeSelect>
        </Field>
      </div>
    </section>
  );
}

export function WatermarkSection({ form, hasLogo }: { form: BrandForm; hasLogo: boolean }) {
  const { control, register, formState } = form;
  const errors = formState.errors.watermark;
  return (
    <section aria-labelledby="brand-watermark-heading" className="space-y-4">
      <h2 id="brand-watermark-heading" className="text-lg font-semibold">
        Watermark
      </h2>
      <Controller
        control={control}
        name="watermark.enabled"
        render={({ field }) => (
          <ToggleRow
            id="brand-watermark-enabled"
            label="Show the logo as a watermark"
            description={
              hasLogo ? "Shown in a corner of every scene." : "Add a logo to turn on the watermark."
            }
            checked={field.value}
            disabled={!hasLogo && !field.value}
            onChange={field.onChange}
          />
        )}
      />
      <div className="grid gap-4 sm:grid-cols-3">
        <Field id="brand-watermark-position" label="Position">
          <NativeSelect id="brand-watermark-position" {...register("watermark.position")}>
            {Object.entries(watermarkPositionLabels).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field
          id="brand-watermark-opacity"
          label="Opacity in percent"
          hint="10 to 80"
          error={errors?.opacityPercent?.message}
        >
          <Input
            id="brand-watermark-opacity"
            type="number"
            min={10}
            max={80}
            step={5}
            {...register("watermark.opacityPercent", { valueAsNumber: true })}
          />
        </Field>
        <Field
          id="brand-watermark-size"
          label="Size in percent of the width"
          hint="5 to 20"
          error={errors?.scalePercent?.message}
        >
          <Input
            id="brand-watermark-size"
            type="number"
            min={5}
            max={20}
            step={1}
            {...register("watermark.scalePercent", { valueAsNumber: true })}
          />
        </Field>
      </div>
    </section>
  );
}

export function CaptionSection({ form, fonts }: { form: BrandForm; fonts: readonly BrandFont[] }) {
  const { control, register, setValue, formState } = form;
  const style = useWatch({ control, name: "captionStyle" });
  const errors = formState.errors.captionStyle;
  return (
    <section aria-labelledby="brand-caption-heading" className="space-y-4">
      <div className="space-y-1">
        <h2 id="brand-caption-heading" className="text-lg font-semibold">
          Caption style
        </h2>
        <p className="text-xs text-muted-foreground">
          Used for subtitles burned into the video and for on-screen captions.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field id="brand-caption-font" label="Caption font">
          <NativeSelect id="brand-caption-font" {...register("captionStyle.font")}>
            {fonts.map((font) => (
              <option key={font.key} value={font.key}>
                {font.family}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field
          id="brand-caption-size"
          label="Size in percent"
          hint="80 to 140"
          error={errors?.sizePercent?.message}
        >
          <Input
            id="brand-caption-size"
            type="number"
            min={80}
            max={140}
            step={5}
            {...register("captionStyle.sizePercent", { valueAsNumber: true })}
          />
        </Field>
        <Field id="brand-caption-position" label="Position">
          <NativeSelect id="brand-caption-position" {...register("captionStyle.position")}>
            <option value="bottom">Bottom</option>
            <option value="middle">Middle</option>
            <option value="top">Top</option>
          </NativeSelect>
        </Field>
        <Field id="brand-caption-background" label="Background">
          <NativeSelect id="brand-caption-background" {...register("captionStyle.background")}>
            <option value="box">Box behind the text</option>
            <option value="outline">Outline around the letters</option>
            <option value="none">None</option>
          </NativeSelect>
        </Field>
        <ColorField
          id="brand-caption-text"
          label="Caption text colour"
          value={style.textColor}
          error={errors?.textColor?.message}
          onChange={(value) => {
            setValue("captionStyle.textColor", value, { shouldDirty: true });
          }}
        />
        {style.background === "none" ? null : (
          <ColorField
            id="brand-caption-fill"
            label={style.background === "box" ? "Box colour" : "Outline colour"}
            value={style.backgroundColor}
            error={errors?.backgroundColor?.message}
            onChange={(value) => {
              setValue("captionStyle.backgroundColor", value, { shouldDirty: true });
            }}
          />
        )}
        {style.background === "none" ? null : (
          <Field
            id="brand-caption-opacity"
            label="Background opacity in percent"
            hint="0 to 100"
            error={errors?.backgroundOpacityPercent?.message}
          >
            <Input
              id="brand-caption-opacity"
              type="number"
              min={0}
              max={100}
              step={5}
              {...register("captionStyle.backgroundOpacityPercent", { valueAsNumber: true })}
            />
          </Field>
        )}
      </div>
    </section>
  );
}

export function EndCardSection({ form }: { form: BrandForm }) {
  const { control, register, formState } = form;
  const errors = formState.errors.endCard;
  return (
    <section aria-labelledby="brand-end-card-heading" className="space-y-4">
      <h2 id="brand-end-card-heading" className="text-lg font-semibold">
        End card
      </h2>
      <Controller
        control={control}
        name="endCard.enabled"
        render={({ field }) => (
          <ToggleRow
            id="brand-end-card-enabled"
            label="Close videos with an end card"
            description="A final screen with your call to action, handle and web address. End card seconds are not charged."
            checked={field.value}
            onChange={field.onChange}
          />
        )}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          id="brand-end-cta"
          label="Call to action"
          hint="For example Follow for more."
          error={errors?.ctaText?.message}
        >
          <Input
            id="brand-end-cta"
            aria-invalid={errors?.ctaText !== undefined}
            {...register("endCard.ctaText")}
          />
        </Field>
        <Field id="brand-end-handle" label="Handle" error={errors?.handle?.message}>
          <Input
            id="brand-end-handle"
            placeholder="@yourname"
            aria-invalid={errors?.handle !== undefined}
            {...register("endCard.handle")}
          />
        </Field>
        <Field id="brand-end-url" label="Web address" error={errors?.url?.message}>
          <Input
            id="brand-end-url"
            type="url"
            inputMode="url"
            placeholder="https://"
            aria-invalid={errors?.url !== undefined}
            {...register("endCard.url")}
          />
        </Field>
        <Field id="brand-end-duration" label="End card length">
          <NativeSelect
            id="brand-end-duration"
            {...register("endCard.durationMs", { valueAsNumber: true })}
          >
            <option value={2000}>2 seconds</option>
            <option value={3000}>3 seconds</option>
            <option value={4000}>4 seconds</option>
            <option value={5000}>5 seconds</option>
          </NativeSelect>
        </Field>
      </div>
      <Controller
        control={control}
        name="endCard.showCredits"
        render={({ field }) => (
          <ToggleRow
            id="brand-end-credits"
            label="Show stock media credits on the end card"
            description="Credits are always listed on the video page and the share page."
            checked={field.value}
            onChange={field.onChange}
          />
        )}
      />
    </section>
  );
}

export function WordsSection({
  form,
  maxBannedWords,
}: {
  form: BrandForm;
  maxBannedWords: number;
}) {
  const { register, formState } = form;
  return (
    <section aria-labelledby="brand-words-heading" className="space-y-4">
      <h2 id="brand-words-heading" className="text-lg font-semibold">
        Words
      </h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          id="brand-hashtags"
          label="Default hashtags"
          hint={`Separated by spaces, up to ${String(MAX_HASHTAGS)}. Added to captions and posts.`}
          error={formState.errors.hashtags?.message}
        >
          <Textarea
            id="brand-hashtags"
            rows={3}
            aria-invalid={formState.errors.hashtags !== undefined}
            {...register("hashtags")}
          />
        </Field>
        <Field
          id="brand-banned-words"
          label="Banned words"
          hint={`One per line, up to ${String(maxBannedWords)}. Kept out of narration, captions and articles.`}
          error={formState.errors.bannedWords?.message}
        >
          <Textarea
            id="brand-banned-words"
            rows={3}
            aria-invalid={formState.errors.bannedWords !== undefined}
            {...register("bannedWords")}
          />
        </Field>
      </div>
    </section>
  );
}
