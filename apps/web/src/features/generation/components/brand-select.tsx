"use client";

import Link from "next/link";

import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { useBrandProfiles } from "@/features/brand/hooks/use-brand-profiles";
import { BRAND_DEFAULT, BRAND_NONE } from "@/features/generation/schemas/generation.schema";

interface BrandSelectProps {
  value: string;
  onChange: (value: string) => void;
  error?: string | null;
}

export function BrandSelect({ value, onChange, error = null }: BrandSelectProps) {
  const { profiles, isPending, isError } = useBrandProfiles();
  const fallback = profiles.find((profile) => profile.isDefault) ?? null;
  const selected =
    value === BRAND_DEFAULT ? fallback : (profiles.find((profile) => profile.id === value) ?? null);
  const empty = !isPending && !isError && profiles.length === 0;
  const hint =
    value === BRAND_NONE
      ? "The video uses the visual style above without your colours, fonts, logo or end card."
      : selected === null
        ? "You have no default brand profile, so the video uses the visual style above."
        : `The video uses the colours, fonts, logo, intro and end card of ${selected.name}.`;
  return (
    <div className="space-y-2">
      <Label htmlFor="create-brand">Brand profile</Label>
      <NativeSelect
        id="create-brand"
        value={value}
        disabled={isPending}
        aria-invalid={error !== null}
        aria-describedby="create-brand-hint"
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        <option value={BRAND_DEFAULT}>
          {fallback === null ? "My default brand" : `My default brand (${fallback.name})`}
        </option>
        {profiles.map((profile) => (
          <option key={profile.id} value={profile.id}>
            {profile.name}
          </option>
        ))}
        <option value={BRAND_NONE}>No brand</option>
      </NativeSelect>
      <p id="create-brand-hint" className="text-xs text-muted-foreground">
        {hint}{" "}
        <Link href="/brand" className="underline underline-offset-4">
          {empty ? "Create a brand profile" : "Manage brand profiles"}
        </Link>
      </p>
      {isError ? (
        <p role="alert" className="text-sm text-destructive">
          Brand profiles could not be loaded. Your default brand is used if you have one.
        </p>
      ) : null}
      {error === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
