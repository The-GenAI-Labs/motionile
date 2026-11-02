"use client";

import Link from "next/link";

import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ExportSkillButton } from "@/features/skills/components/export-skill-button";
import { RollbackButton } from "@/features/skills/components/rollback-button";
import { ScanReport } from "@/features/skills/components/scan-report";
import { ScanStatusBadge } from "@/features/skills/components/scan-status-badge";
import { VersionDiff } from "@/features/skills/components/version-diff";
import { skillErrorMessage } from "@/features/skills/errors";
import { useSkill, useSkillVersions } from "@/features/skills/hooks/use-skills";
import { skillsPaths } from "@/features/skills/paths";
import type { SkillVersion } from "@/features/skills/types/skills.types";
import { formatDateTime } from "@/lib/utils/format";

function VersionActions({
  skillId,
  slug,
  version,
}: {
  skillId: string;
  slug: string;
  version: SkillVersion;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {version.scanStatus === "passed" && !version.isCurrent ? (
        <RollbackButton skillId={skillId} version={version.version} />
      ) : null}
      <ExportSkillButton
        skillId={skillId}
        slug={slug}
        version={version.version}
        size="sm"
        label={`Export v${String(version.version)}`}
      />
    </div>
  );
}

export function VersionsView({ skillId }: { skillId: string }) {
  const skill = useSkill(skillId);
  const versions = useSkillVersions(skillId);
  const failure = skill.error ?? versions.error;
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
  if (skill.data === undefined || versions.data === undefined) {
    return <LoadingSpinner label="Loading the versions" showLabel />;
  }
  const ordered = [...versions.data.items].sort((left, right) => right.version - left.version);
  const slug = skill.data.slug;
  return (
    <div className="space-y-10">
      <Table>
        <TableCaption className="sr-only">{`Versions of ${skill.data.name}`}</TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead scope="col">Version</TableHead>
            <TableHead scope="col">Saved</TableHead>
            <TableHead scope="col">Scan</TableHead>
            <TableHead scope="col">Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {ordered.map((version) => (
            <TableRow key={version.version}>
              <TableCell className="font-mono">
                v{version.version}{" "}
                {version.isCurrent ? <Badge variant="success">Current</Badge> : null}
              </TableCell>
              <TableCell>{formatDateTime(version.createdAt)}</TableCell>
              <TableCell>
                <div className="flex flex-col items-start gap-2">
                  <ScanStatusBadge status={version.scanStatus} />
                  {version.scanStatus === "flagged" ? (
                    <details className="text-sm">
                      <summary className="cursor-pointer rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none">
                        {`Why version ${String(version.version)} was flagged`}
                      </summary>
                      <div className="mt-2">
                        <ScanReport
                          status={version.scanStatus}
                          reasons={version.reasons}
                          warnings={version.scanWarnings}
                          scannedAt={version.scannedAt}
                          overridden={version.overridden}
                        />
                      </div>
                    </details>
                  ) : null}
                </div>
              </TableCell>
              <TableCell>
                <VersionActions skillId={skillId} slug={slug} version={version} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {ordered.length < 2 ? null : <VersionDiff skillId={skillId} versions={ordered} />}
    </div>
  );
}
