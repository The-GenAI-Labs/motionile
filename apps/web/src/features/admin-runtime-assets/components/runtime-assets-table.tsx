"use client";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import {
  BOOLEAN_OPTIONS,
  booleanFromValue,
  FilterPanel,
  optionsFromValues,
  SelectFilter,
  valueFromBoolean,
} from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { EditRuntimeAssetDialog } from "@/features/admin-runtime-assets/components/edit-runtime-asset-dialog";
import { RuntimeAssetEnabledToggle } from "@/features/admin-runtime-assets/components/runtime-asset-enabled-toggle";
import { RuntimeAssetPreview } from "@/features/admin-runtime-assets/components/runtime-asset-preview";
import { adminRuntimeAssetErrorMessage } from "@/features/admin-runtime-assets/errors";
import {
  toRuntimeAssetFilters,
  useRuntimeAssetFilterState,
} from "@/features/admin-runtime-assets/hooks/use-runtime-asset-filters";
import { useRuntimeAssets } from "@/features/admin-runtime-assets/hooks/use-runtime-assets";
import {
  formatAssetSize,
  isSecureUrl,
  RUNTIME_ASSET_KINDS,
  runtimeAssetKindLabels,
} from "@/features/admin-runtime-assets/schemas/admin-runtime-assets.schema";
import type { RuntimeAsset } from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDate } from "@/lib/utils/format";

const KIND_OPTIONS = optionsFromValues(RUNTIME_ASSET_KINDS, runtimeAssetKindLabels);
const LINK_CLASS =
  "rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

const column = createDataTableColumnHelper<RuntimeAsset>();

const columns = [
  column.display({
    id: "preview",
    header: "Preview",
    cell: ({ row }) => <RuntimeAssetPreview asset={row.original} />,
  }),
  column.display({
    id: "asset",
    header: "Asset",
    cell: ({ row }) => (
      <div className="flex max-w-72 flex-col gap-0.5">
        <span className="truncate font-medium">{row.original.title}</span>
        <span className="truncate font-mono text-xs text-muted-foreground">
          {row.original.slug}
        </span>
        {row.original.tags.length > 0 ? (
          <span className="truncate text-xs text-muted-foreground">
            {row.original.tags.join(", ")}
          </span>
        ) : null}
      </div>
    ),
  }),
  column.display({
    id: "kind",
    header: "Kind",
    cell: ({ row }) => runtimeAssetKindLabels[row.original.kind],
  }),
  column.display({
    id: "size",
    header: "Size",
    cell: ({ row }) => <span className="font-mono">{formatAssetSize(row.original.sizeBytes)}</span>,
  }),
  column.display({
    id: "licence",
    header: "Licence",
    cell: ({ row }) => (
      <div className="flex max-w-56 flex-col gap-0.5">
        {isSecureUrl(row.original.licenceUrl) ? (
          <a
            href={row.original.licenceUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={LINK_CLASS}
          >
            {row.original.licence}
          </a>
        ) : (
          <span>{row.original.licence}</span>
        )}
        {isSecureUrl(row.original.sourceUrl) ? (
          <a
            href={row.original.sourceUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={`${LINK_CLASS} truncate text-xs text-muted-foreground`}
          >
            {row.original.author}
          </a>
        ) : (
          <span className="truncate text-xs text-muted-foreground">{row.original.author}</span>
        )}
      </div>
    ),
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => (
      <div className="flex flex-col items-start gap-1">
        <Badge variant={row.original.enabled ? "success" : "outline"}>
          {row.original.enabled ? "Enabled" : "Disabled"}
        </Badge>
        {row.original.attributionRequired ? (
          <Badge variant="outline">Needs attribution</Badge>
        ) : null}
      </div>
    ),
  }),
  column.display({
    id: "added",
    header: "Added",
    cell: ({ row }) => formatDate(row.original.createdAt),
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex flex-wrap gap-2">
        <EditRuntimeAssetDialog asset={row.original} />
        <RuntimeAssetEnabledToggle asset={row.original} />
      </div>
    ),
  }),
];

export function RuntimeAssetsTable() {
  const [state, setState] = useRuntimeAssetFilterState();
  const assets = useRuntimeAssets(toRuntimeAssetFilters(state));
  return (
    <div className="space-y-5">
      <FilterPanel
        label="Runtime asset filters"
        onClear={() => {
          void setState(null);
        }}
      >
        <SelectFilter
          id="runtime-asset-kind"
          label="Kind"
          value={state.kind ?? ""}
          options={KIND_OPTIONS}
          onChange={(value) => {
            void setState({ kind: RUNTIME_ASSET_KINDS.find((kind) => kind === value) ?? null });
          }}
        />
        <SelectFilter
          id="runtime-asset-enabled"
          label="Enabled"
          value={valueFromBoolean(state.enabled)}
          options={BOOLEAN_OPTIONS}
          onChange={(value) => void setState({ enabled: booleanFromValue(value) })}
        />
      </FilterPanel>
      <PagedTable
        caption="Runtime assets"
        columns={columns}
        rows={flattenCursorPages(assets.data?.pages)}
        getRowId={(asset) => asset.id}
        isPending={assets.isPending}
        errorMessage={assets.isError ? adminRuntimeAssetErrorMessage(assets.error) : null}
        onRetry={() => {
          void assets.refetch();
        }}
        emptyState="No runtime assets match these filters."
        hasNextPage={assets.hasNextPage}
        isFetchingNextPage={assets.isFetchingNextPage}
        fetchNextPage={assets.fetchNextPage}
      />
    </div>
  );
}
