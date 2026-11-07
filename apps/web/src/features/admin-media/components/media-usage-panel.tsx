"use client";

import { useState } from "react";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { adminMediaErrorMessage } from "@/features/admin-media/errors";
import { useMediaUsage } from "@/features/admin-media/hooks/use-media-usage";
import type { MediaUsage, MediaUsageRow } from "@/features/admin-media/types/admin-media.types";
import {
  DEFAULT_USAGE_DAYS,
  formatMicrosUsd,
  USAGE_RANGES,
  usageKindLabels,
  usageProviderLabel,
} from "@/features/admin-media/usage";
import { formatCredits, formatDate } from "@/lib/utils/format";

const column = createDataTableColumnHelper<MediaUsageRow>();

const columns = [
  column.display({
    id: "provider",
    header: "Provider",
    cell: ({ row }) => usageProviderLabel(row.original.provider),
  }),
  column.display({
    id: "kind",
    header: "Use",
    cell: ({ row }) => usageKindLabels[row.original.kind],
  }),
  column.display({
    id: "count",
    header: "Calls",
    cell: ({ row }) => <span className="font-mono">{formatCredits(row.original.count)}</span>,
  }),
  column.display({
    id: "cost",
    header: "Cost",
    cell: ({ row }) => (
      <span className="font-mono">{formatMicrosUsd(row.original.costMicrosUsd)}</span>
    ),
  }),
];

function Totals({ usage }: { usage: MediaUsage }) {
  return (
    <section aria-label="Totals" className="rounded-xl border bg-surface p-4">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Generated images</dt>
          <dd className="font-mono text-lg">{formatCredits(usage.generatedImages)}</dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Stock searches</dt>
          <dd className="font-mono text-lg">{formatCredits(usage.stockSearches)}</dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Provider cost</dt>
          <dd className="font-mono text-lg">{formatMicrosUsd(usage.costMicrosUsd)}</dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Since</dt>
          <dd className="font-mono text-lg">{formatDate(usage.since)}</dd>
        </div>
      </dl>
    </section>
  );
}

export function MediaUsagePanel() {
  const [days, setDays] = useState<number>(DEFAULT_USAGE_DAYS);
  const usage = useMediaUsage(days);
  return (
    <div className="space-y-6">
      <section
        aria-label="Period"
        className="flex flex-wrap items-center gap-2 rounded-xl border bg-surface p-4"
      >
        {USAGE_RANGES.map((range) => (
          <Button
            key={range}
            type="button"
            size="sm"
            variant={range === days ? "default" : "outline"}
            aria-pressed={range === days}
            onClick={() => {
              setDays(range);
            }}
          >
            {`Last ${String(range)} days`}
          </Button>
        ))}
      </section>
      {usage.isPending ? (
        <Skeleton role="status" aria-label="Loading media usage" className="h-64" />
      ) : null}
      {usage.isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          <p>{adminMediaErrorMessage(usage.error)}</p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              void usage.refetch();
            }}
          >
            Try again
          </Button>
        </div>
      ) : null}
      {usage.data ? (
        <>
          <Totals usage={usage.data} />
          <DataTable
            caption="Media provider usage"
            columns={columns}
            data={usage.data.rows}
            getRowId={(row) => `${row.provider}-${row.kind}`}
            emptyState="No image generation or stock searches in this period."
          />
          <p className="text-xs text-muted-foreground">
            Costs are the provider prices recorded with each call. Stock searches are free.
          </p>
        </>
      ) : null}
    </div>
  );
}
