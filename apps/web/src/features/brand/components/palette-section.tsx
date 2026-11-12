"use client";

import { CheckIcon, Loader2Icon, PaletteIcon, TriangleAlertIcon } from "lucide-react";
import { type UseFormReturn, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  checkCaptionStyle,
  checkPalette,
  colorInputValue,
  formatRatio,
  paletteRoles,
  roleLabels,
} from "@/features/brand/contrast";
import { brandErrorMessage } from "@/features/brand/errors";
import { useSuggestBrandPalette } from "@/features/brand/hooks/use-brand-profiles";
import type { BrandFormValues } from "@/features/brand/schemas/brand.schema";
import type { ContrastPair, PaletteRole } from "@/features/brand/types/brand.types";

type BrandForm = UseFormReturn<BrandFormValues>;

interface ColorFieldProps {
  id: string;
  label: string;
  value: string;
  error: string | undefined;
  onChange: (value: string) => void;
}

export function ColorField({ id, label, value, error, onChange }: ColorFieldProps) {
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex items-center gap-2">
        <input
          type="color"
          aria-label={`Pick the ${label.toLowerCase()}`}
          value={colorInputValue(value)}
          className="h-9 w-10 shrink-0 cursor-pointer rounded-md border bg-surface p-1"
          onChange={(event) => {
            onChange(event.target.value.toUpperCase());
          }}
        />
        <Input
          id={id}
          value={value}
          spellCheck={false}
          autoComplete="off"
          className="font-mono uppercase"
          aria-invalid={error !== undefined}
          onChange={(event) => {
            onChange(event.target.value.trim());
          }}
        />
      </div>
      {error === undefined ? null : (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

export function ContrastList({ checks }: { checks: readonly ContrastPair[] }) {
  const failing = checks.filter((check) => !check.passes);
  return (
    <div className="space-y-2">
      <p role="status" className="text-sm">
        {failing.length === 0
          ? "Every colour pair is readable for WCAG AA."
          : `${String(failing.length)} colour ${failing.length === 1 ? "pair is" : "pairs are"} too low in contrast. Saving is refused until they pass.`}
      </p>
      <ul aria-label="Contrast checks" className="grid gap-1 text-xs sm:grid-cols-2">
        {checks.map((check) => (
          <li
            key={check.pair}
            className={
              check.passes
                ? "flex items-center gap-2 text-subtle-foreground"
                : "flex items-center gap-2 font-medium text-foreground"
            }
          >
            {check.passes ? (
              <CheckIcon aria-hidden="true" className="size-3 text-success" />
            ) : (
              <TriangleAlertIcon aria-hidden="true" className="size-3 text-destructive" />
            )}
            <span>
              {`${check.label}: ${formatRatio(check.ratio)}, ${check.passes ? "passes" : "too low"} (needs ${formatRatio(check.target)})`}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

interface PaletteSectionProps {
  form: BrandForm;
  profileId: string | null;
  hasLogo: boolean;
}

export function PaletteSection({ form, profileId, hasLogo }: PaletteSectionProps) {
  const { control, formState, setValue } = form;
  const [palette, captionStyle] = useWatch({ control, name: ["palette", "captionStyle"] });
  const suggest = useSuggestBrandPalette(profileId ?? "");
  const checks = [...checkPalette(palette), ...checkCaptionStyle(captionStyle)];
  const setRole = (role: PaletteRole, value: string) => {
    setValue(`palette.${role}`, value, {
      shouldDirty: true,
      shouldValidate: formState.isSubmitted,
    });
  };
  const suggestion = suggest.data;
  return (
    <section aria-labelledby="brand-palette-heading" className="space-y-4">
      <h2 id="brand-palette-heading" className="text-lg font-semibold">
        Colours
      </h2>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {paletteRoles.map((role) => (
          <ColorField
            key={role}
            id={`brand-palette-${role}`}
            label={`${roleLabels[role]} colour`}
            value={palette[role]}
            error={formState.errors.palette?.[role]?.message}
            onChange={(value) => {
              setRole(role, value);
            }}
          />
        ))}
      </div>
      <ContrastList checks={checks} />
      <div className="space-y-3 rounded-lg border p-3">
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant="outline"
            disabled={profileId === null || !hasLogo || suggest.isPending}
            onClick={() => {
              suggest.mutate();
            }}
          >
            {suggest.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : (
              <PaletteIcon aria-hidden="true" />
            )}
            Generate from logo
          </Button>
          <p className="text-xs text-muted-foreground">
            {hasLogo
              ? "Motionile picks colours from your logo and adjusts them until every pair is readable."
              : "Add a logo to generate colours from it."}
          </p>
        </div>
        {suggest.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {brandErrorMessage(suggest.error)}
          </p>
        ) : null}
        {suggestion === undefined ? null : (
          <div className="space-y-2">
            <ul aria-label="Suggested colours" className="flex flex-wrap gap-2">
              {paletteRoles.map((role) => (
                <li key={role} className="flex items-center gap-2 text-xs">
                  <span
                    aria-hidden="true"
                    className="size-5 rounded border"
                    style={{ backgroundColor: suggestion.palette[role] }}
                  />
                  {`${roleLabels[role]} ${suggestion.palette[role]}`}
                </li>
              ))}
            </ul>
            {suggestion.warnings.map((warning) => (
              <p key={warning} className="text-xs text-muted-foreground">
                {warning}
              </p>
            ))}
            <Button
              type="button"
              size="sm"
              onClick={() => {
                for (const role of paletteRoles) {
                  setRole(role, suggestion.palette[role]);
                }
              }}
            >
              Use these colours
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}
