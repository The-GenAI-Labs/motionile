"use client";

import Link from "next/link";
import { useId } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  MAX_PINNED_SKILLS,
  pinnedLayerLabels,
  pinnedLayerLimits,
} from "@/features/generation/schemas/generation.schema";
import type { PinnedSkill, PinnedSkillLayer } from "@/features/generation/types/generation.types";
import { useSkillList } from "@/features/skills/hooks/use-skills";

interface Candidate extends PinnedSkill {
  name: string;
  description: string;
  isUser: boolean;
}

interface PinnedSkillsPickerProps {
  value: readonly PinnedSkill[];
  onChange: (next: PinnedSkill[]) => void;
  error?: string | null;
  failingSkillId?: string | null;
}

const layers = [
  "style",
  "format",
  "visual",
  "domain",
] as const satisfies readonly PinnedSkillLayer[];

const layerHint = {
  style: "Replaces the visual style chosen above.",
  format: "Your own version of a video type. Its base type must match the video type above.",
  visual: "Presentation techniques for the scenes.",
  domain: "Subject knowledge and tone.",
} as const satisfies Record<PinnedSkillLayer, string>;

const systemPinnable = (layer: PinnedSkillLayer): boolean =>
  layer !== "style" && layer !== "format";

export function PinnedSkillsPicker({
  value,
  onChange,
  error = null,
  failingSkillId = null,
}: PinnedSkillsPickerProps) {
  const skills = useSkillList({});
  const headingId = useId();
  const mine: Candidate[] = skills.skills
    .filter(
      (skill) => skill.enabled && skill.currentVersion !== null && skill.status !== "archived",
    )
    .map((skill) => ({
      id: skill.id,
      slug: skill.slug,
      layer: skill.layer,
      name: skill.name,
      description: skill.description,
      isUser: true,
    }));
  const builtIn: Candidate[] = skills.system
    .filter((skill) => systemPinnable(skill.layer))
    .map((skill) => ({
      id: skill.id,
      slug: skill.slug,
      layer: skill.layer,
      name: skill.name,
      description: skill.description,
      isUser: false,
    }));
  const candidates = [...mine, ...builtIn];
  const toggle = (candidate: Candidate, checked: boolean) => {
    onChange(
      checked
        ? [...value, { id: candidate.id, slug: candidate.slug, layer: candidate.layer }]
        : value.filter((pinned) => pinned.id !== candidate.id),
    );
  };
  return (
    <fieldset className="space-y-4" aria-describedby={error ? `${headingId}-error` : undefined}>
      <legend className="text-sm font-medium">Pinned skills</legend>
      <p className="text-xs text-muted-foreground">
        Pin skills to always use them for this video. You can pin one style, one video type, three
        visual and two domain skills. Pinned skills share one size budget; if they are too long to
        fit together, Motionile tells you which one to unpin.{" "}
        <Link href="/skills" className="underline underline-offset-4">
          Manage your skills
        </Link>
      </p>
      {skills.isPending ? (
        <Skeleton role="status" aria-label="Loading your skills" className="h-12 w-full" />
      ) : null}
      {skills.isError ? (
        <p role="alert" className="text-sm text-destructive">
          Your skills could not be loaded. Motionile will choose skills for you.
        </p>
      ) : null}
      {layers.map((layer) => {
        const inLayer = candidates.filter((candidate) => candidate.layer === layer);
        if (inLayer.length === 0) {
          return null;
        }
        const pinnedInLayer = value.filter((pinned) => pinned.layer === layer).length;
        const limit = pinnedLayerLimits[layer];
        return (
          <fieldset key={layer} className="space-y-2">
            <legend className="text-sm text-subtle-foreground">
              {`${pinnedLayerLabels[layer]} skills, up to ${String(limit)}`}
            </legend>
            <p className="text-xs text-muted-foreground">{layerHint[layer]}</p>
            <ul className="space-y-1 rounded-lg border bg-surface p-2">
              {inLayer.map((candidate) => {
                const checked = value.some((pinned) => pinned.id === candidate.id);
                const id = `${headingId}-${candidate.id}`;
                return (
                  <li key={candidate.id} className="flex items-start gap-2 p-1 text-sm">
                    <input
                      id={id}
                      type="checkbox"
                      checked={checked}
                      disabled={
                        !checked && (pinnedInLayer >= limit || value.length >= MAX_PINNED_SKILLS)
                      }
                      aria-invalid={failingSkillId === candidate.id}
                      className="mt-1 size-4 accent-primary"
                      onChange={(event) => {
                        toggle(candidate, event.target.checked);
                      }}
                    />
                    <Label htmlFor={id} className="flex-col items-start gap-0 font-normal">
                      <span className="flex flex-wrap items-center gap-2">
                        {candidate.name}
                        <Badge variant={candidate.isUser ? "secondary" : "outline"}>
                          {candidate.isUser ? "Yours" : "Built in"}
                        </Badge>
                      </span>
                      <span className="text-xs text-muted-foreground">{candidate.description}</span>
                    </Label>
                  </li>
                );
              })}
            </ul>
            <p role="status" className="text-xs text-muted-foreground">
              {`${String(pinnedInLayer)} of ${String(limit)} ${pinnedLayerLabels[layer].toLowerCase()} skills pinned${pinnedInLayer >= limit ? ". The limit is reached." : ""}`}
            </p>
          </fieldset>
        );
      })}
      {!skills.isPending && !skills.isError && candidates.length === 0 ? (
        <p className="rounded-lg border border-dashed p-3 text-sm text-subtle-foreground">
          No skills are available to pin yet.
        </p>
      ) : null}
      {skills.hasNextPage ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={skills.isFetchingNextPage}
          onClick={() => {
            void skills.fetchNextPage();
          }}
        >
          Show more skills
        </Button>
      ) : null}
      {error ? (
        <p id={`${headingId}-error`} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
