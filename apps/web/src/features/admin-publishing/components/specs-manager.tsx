"use client";

import { useState } from "react";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { SpecEditDialog } from "@/features/admin-publishing/components/spec-edit-dialog";
import {
  adminPublishingErrorMessage,
  adminPublishingGuidance,
} from "@/features/admin-publishing/errors";
import { usePlatformSpecs } from "@/features/admin-publishing/hooks/use-admin-publishing";
import {
  sourceUrlsOf,
  verifiedOnOf,
} from "@/features/admin-publishing/schemas/admin-publishing.schema";
import type { PlatformSpec } from "@/features/admin-publishing/types/admin-publishing.types";
import { platformName } from "@/features/publishing/platforms";
import { formatCredits, formatDate } from "@/lib/utils/format";

const column = createDataTableColumnHelper<PlatformSpec>();

const SECONDS_PER_MINUTE = 60;
const MS_PER_SECOND = 1_000;
const BYTES_PER_MB = 1_048_576;

const durationText = (spec: PlatformSpec): string =>
  `${String(spec.minDurationMs / MS_PER_SECOND)}-${String(Math.round(spec.maxDurationMs / MS_PER_SECOND))} s (${(spec.maxDurationMs / MS_PER_SECOND / SECONDS_PER_MINUTE).toFixed(1)} min max)`;

const verifiedText = (spec: PlatformSpec): string => {
  const verifiedOn = verifiedOnOf(spec);
  return verifiedOn === null ? "Not recorded" : formatDate(`${verifiedOn}T00:00:00Z`);
};

const makeColumns = (onSaved: () => void, onConflict: () => void) => [
  column.display({
    id: "platform",
    header: "Platform",
    cell: ({ row }) => (
      <div className="flex flex-col">
        <span className="font-medium">{platformName(row.original.platform)}</span>
        <span className="font-mono text-xs text-muted-foreground">
          {`${row.original.contentKind} · version ${String(row.original.version)}`}
        </span>
      </div>
    ),
  }),
  column.display({
    id: "enabled",
    header: "Enabled",
    cell: ({ row }) => (
      <Badge variant={row.original.isEnabled ? "success" : "outline"}>
        {row.original.isEnabled ? "Enabled" : "Disabled"}
      </Badge>
    ),
  }),
  column.display({
    id: "limits",
    header: "Limits",
    cell: ({ row }) => (
      <div className="flex flex-col font-mono text-xs">
        <span>{`Caption ${formatCredits(row.original.captionMaxChars)} (${row.original.countingMethod})`}</span>
        <span>{durationText(row.original)}</span>
        <span>{`File ${String(Math.round(row.original.maxSizeBytes / BYTES_PER_MB))} MB`}</span>
      </div>
    ),
  }),
  column.display({
    id: "rates",
    header: "Rate limits",
    cell: ({ row }) => (
      <div className="flex flex-col font-mono text-xs">
        <span>{`${String(row.original.rateLimitPerHour)} per hour`}</span>
        {row.original.rateLimitPerDay ? (
          <span>{`${String(row.original.rateLimitPerDay)} per day`}</span>
        ) : null}
        {row.original.accountLimitPerDay ? (
          <span>{`${String(row.original.accountLimitPerDay)} per account per day`}</span>
        ) : null}
      </div>
    ),
  }),
  column.display({
    id: "api",
    header: "API version",
    cell: ({ row }) => <span className="font-mono text-xs">{row.original.apiVersion ?? "-"}</span>,
  }),
  column.display({
    id: "verified",
    header: "Verified on",
    cell: ({ row }) => (
      <div className="flex flex-col text-sm">
        <span>{verifiedText(row.original)}</span>
        <span className="text-xs text-muted-foreground">
          {`${String(sourceUrlsOf(row.original).length)} official sources`}
        </span>
      </div>
    ),
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <SpecEditDialog spec={row.original} onSaved={onSaved} onConflict={onConflict} />
    ),
  }),
];

export function SpecsManager() {
  const specs = usePlatformSpecs();
  const [conflict, setConflict] = useState(false);
  if (specs.isPending) {
    return <Skeleton role="status" aria-label="Loading specifications" className="h-64" />;
  }
  if (specs.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminPublishingErrorMessage(specs.error)}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void specs.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {conflict ? (
        <p role="alert" className="text-sm text-destructive">
          {adminPublishingGuidance["platform_spec_version_conflict"]}
        </p>
      ) : null}
      <DataTable
        caption="Platform specifications"
        columns={makeColumns(
          () => {
            setConflict(false);
          },
          () => {
            setConflict(true);
          },
        )}
        data={specs.data.items}
        getRowId={(spec) => spec.platform}
        emptyState="No platform specifications are seeded."
      />
    </div>
  );
}
