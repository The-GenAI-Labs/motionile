"use client";

import Link from "next/link";

import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Button } from "@/components/ui/button";
import { EditSkillForm } from "@/features/skills/components/skill-form";
import { skillErrorMessage } from "@/features/skills/errors";
import { useSkill, useSkillVersion } from "@/features/skills/hooks/use-skills";
import { skillsPaths } from "@/features/skills/paths";
import type { SkillFormValues } from "@/features/skills/schemas/skills.schema";
import type { SkillVersionDetail } from "@/features/skills/types/skills.types";

const initialValuesOf = (version: SkillVersionDetail): SkillFormValues => ({
  name: version.name,
  description: version.description,
  license: version.license ?? "",
  layer: version.layer,
  tokens: version.tokens ?? "",
  body: version.body,
  formatBase: version.formatBase ?? "",
  files: [],
  keepFiles: version.files.map((file) => file.path),
});

export function EditSkill({ skillId }: { skillId: string }) {
  const skill = useSkill(skillId);
  const version = useSkillVersion(skillId, skill.data?.latestVersion ?? null);
  const failure = skill.error ?? version.error;
  if (failure !== null) {
    return (
      <div role="alert" className="space-y-3 text-sm text-destructive">
        <p>{skillErrorMessage(failure)}</p>
        <Button asChild variant="outline" size="sm">
          <Link href={skillsPaths.root}>Back to skills</Link>
        </Button>
      </div>
    );
  }
  if (version.data === undefined) {
    return <LoadingSpinner label="Loading the skill" showLabel />;
  }
  return (
    <EditSkillForm
      skillId={skillId}
      initialValues={initialValuesOf(version.data)}
      existingFiles={version.data.files}
    />
  );
}
