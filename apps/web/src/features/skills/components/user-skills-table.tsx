"use client";

import Link from "next/link";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScanStatusBadge } from "@/features/skills/components/scan-status-badge";
import { SkillEnabledSwitch } from "@/features/skills/components/skill-enabled-switch";
import { skillErrorMessage } from "@/features/skills/errors";
import { skillsPaths } from "@/features/skills/paths";
import { layerLabels } from "@/features/skills/schemas/skills.schema";
import type { UserSkill } from "@/features/skills/types/skills.types";
import { formatDate } from "@/lib/utils/format";

const column = createDataTableColumnHelper<UserSkill>();

const columns = [
  column.display({
    id: "name",
    header: "Skill",
    cell: ({ row }) => (
      <div className="flex max-w-80 flex-col">
        <Link
          href={skillsPaths.skill(row.original.id)}
          className="truncate rounded-sm font-medium hover:underline focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
        >
          {row.original.name}
        </Link>
        <span className="truncate text-xs text-muted-foreground">{row.original.description}</span>
      </div>
    ),
  }),
  column.display({
    id: "layer",
    header: "Layer",
    cell: ({ row }) => <Badge variant="outline">{layerLabels[row.original.layer]}</Badge>,
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => (
      <span className="capitalize">
        {row.original.status}
        {row.original.currentVersion === null ? "" : ` · v${String(row.original.currentVersion)}`}
      </span>
    ),
  }),
  column.display({
    id: "scan",
    header: "Scan",
    cell: ({ row }) => <ScanStatusBadge status={row.original.latestScanStatus} />,
  }),
  column.display({
    id: "enabled",
    header: "Enabled",
    cell: ({ row }) => (
      <SkillEnabledSwitch
        skillId={row.original.id}
        name={row.original.name}
        enabled={row.original.enabled}
      />
    ),
  }),
  column.display({
    id: "updated",
    header: "Updated",
    cell: ({ row }) => formatDate(row.original.updatedAt),
  }),
];

interface UserSkillsTableProps {
  skills: UserSkill[];
  isPending: boolean;
  error: unknown;
  onRetry: () => void;
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  fetchNextPage: () => unknown;
}

export function UserSkillsTable({
  skills,
  isPending,
  error,
  onRetry,
  hasNextPage,
  isFetchingNextPage,
  fetchNextPage,
}: UserSkillsTableProps) {
  return (
    <PagedTable
      caption="Your skills"
      columns={columns}
      rows={skills}
      getRowId={(skill) => skill.id}
      isPending={isPending}
      errorMessage={error === null ? null : skillErrorMessage(error)}
      onRetry={onRetry}
      emptyState={
        <EmptyState
          headingLevel={3}
          title="No skills yet"
          description="You have no skills yet. Create one to teach Motionile your style or subject, or import a skill archive."
          action={
            <Button asChild variant="outline" size="sm">
              <Link href={skillsPaths.new}>Create a skill</Link>
            </Button>
          }
        />
      }
      hasNextPage={hasNextPage}
      isFetchingNextPage={isFetchingNextPage}
      fetchNextPage={fetchNextPage}
    />
  );
}
