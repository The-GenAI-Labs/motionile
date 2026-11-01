"use client";

import { HistoryIcon, PencilIcon } from "lucide-react";
import Link from "next/link";

import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { PageHeader } from "@/components/shared/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DeleteSkillButton } from "@/features/skills/components/delete-skill-button";
import { ExportSkillButton } from "@/features/skills/components/export-skill-button";
import { FindingList } from "@/features/skills/components/finding-list";
import { ScanReport } from "@/features/skills/components/scan-report";
import { SkillEnabledSwitch } from "@/features/skills/components/skill-enabled-switch";
import { SkillTryPanel } from "@/features/skills/components/skill-try-panel";
import { skillErrorMessage } from "@/features/skills/errors";
import { useSkill, useSkillVersion } from "@/features/skills/hooks/use-skills";
import { skillsPaths } from "@/features/skills/paths";
import { formatBytes, layerLabels } from "@/features/skills/schemas/skills.schema";
import type { UserSkillDetail } from "@/features/skills/types/skills.types";

function SkillSummary({ skill }: { skill: UserSkillDetail }) {
  return (
    <section aria-labelledby="skill-summary-heading" className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <h2 id="skill-summary-heading" className="font-mono text-lg">
            {skill.slug}
          </h2>
          <p className="max-w-2xl text-sm text-subtle-foreground">{skill.description}</p>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline">{layerLabels[skill.layer]}</Badge>
            <Badge variant="secondary" className="capitalize">
              {skill.status}
            </Badge>
            <span className="font-mono text-sm text-muted-foreground">
              {skill.currentVersion === null
                ? "No version in use yet"
                : `Version ${String(skill.currentVersion)} in use`}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-sm">{skill.enabled ? "Enabled" : "Disabled"}</span>
          <SkillEnabledSwitch skillId={skill.id} name={skill.name} enabled={skill.enabled} />
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button asChild variant="outline">
          <Link href={skillsPaths.edit(skill.id)}>
            <PencilIcon aria-hidden="true" /> Edit
          </Link>
        </Button>
        <Button asChild variant="outline">
          <Link href={skillsPaths.versions(skill.id)}>
            <HistoryIcon aria-hidden="true" /> Versions
          </Link>
        </Button>
        <ExportSkillButton skillId={skill.id} slug={skill.slug} />
        <DeleteSkillButton skillId={skill.id} name={skill.name} />
      </div>
    </section>
  );
}

function ScanSection({ skill }: { skill: UserSkillDetail }) {
  const latest = useSkillVersion(skill.id, skill.latestVersion);
  const usesOlderVersion =
    skill.currentVersion !== null && skill.currentVersion !== skill.latestVersion;
  return (
    <section aria-labelledby="scan-heading" className="space-y-4">
      <h2 id="scan-heading" className="text-xl font-semibold">
        {`Safety scan of version ${String(skill.latestVersion)}`}
      </h2>
      {latest.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {skillErrorMessage(latest.error)}
        </p>
      ) : null}
      {latest.data === undefined ? (
        latest.isError ? null : (
          <LoadingSpinner label="Loading the scan result" showLabel />
        )
      ) : (
        <>
          <ScanReport
            status={latest.data.scanStatus}
            reasons={latest.data.reasons}
            warnings={latest.data.scanWarnings}
            scannedAt={latest.data.scannedAt}
            overridden={latest.data.overridden}
            overrideReason={latest.data.overrideReason}
          />
          {latest.data.scanStatus !== "passed" && usesOlderVersion ? (
            <p className="text-sm text-subtle-foreground">
              {`Version ${String(skill.currentVersion)} stays in use until this version passes.`}
            </p>
          ) : null}
          <FindingList findings={latest.data.warnings} label="Warnings" tone="warning" />
          {latest.data.files.length === 0 ? null : (
            <section aria-label="Reference files" className="space-y-2">
              <h3 className="text-sm font-medium">Reference files</h3>
              <ul className="space-y-1 text-sm">
                {latest.data.files.map((file) => (
                  <li key={file.path} className="flex gap-3">
                    <span className="font-mono">{file.path}</span>
                    <span className="text-muted-foreground">
                      {file.contentType} · {formatBytes(file.sizeBytes)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </section>
  );
}

export function SkillDetail({ skillId }: { skillId: string }) {
  const skill = useSkill(skillId);
  if (skill.isError) {
    return (
      <div role="alert" className="space-y-3 text-sm text-destructive">
        <p>{skillErrorMessage(skill.error)}</p>
        <Button asChild variant="outline" size="sm">
          <Link href={skillsPaths.root}>Back to skills</Link>
        </Button>
      </div>
    );
  }
  if (skill.data === undefined) {
    return <LoadingSpinner label="Loading the skill" showLabel />;
  }
  return (
    <div className="space-y-10">
      <PageHeader title={skill.data.name} eyebrow="Skill" />
      <SkillSummary skill={skill.data} />
      <ScanSection skill={skill.data} />
      <SkillTryPanel skill={skill.data} />
    </div>
  );
}
