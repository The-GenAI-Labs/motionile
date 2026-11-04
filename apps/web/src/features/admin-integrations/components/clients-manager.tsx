"use client";

import { PlugIcon } from "lucide-react";
import { useState } from "react";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import {
  BOOLEAN_OPTIONS,
  FilterPanel,
  optionsFromValues,
  SelectFilter,
  TextFilter,
} from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import {
  BlockClientDialog,
  ClientStateButton,
} from "@/features/admin-integrations/components/client-actions";
import { CreateClientDialog } from "@/features/admin-integrations/components/create-client-dialog";
import { adminIntegrationsErrorMessage } from "@/features/admin-integrations/errors";
import { useClients } from "@/features/admin-integrations/hooks/use-admin-integrations";
import {
  clientFiltersFrom,
  REGISTRATION_TYPES,
  registrationTypeLabels,
} from "@/features/admin-integrations/schemas/admin-integrations.schema";
import type { McpClient } from "@/features/admin-integrations/types/admin-integrations.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { useDebouncedValue } from "@/lib/hooks/use-debounced-value";
import { formatDate } from "@/lib/utils/format";

const SEARCH_DEBOUNCE_MS = 300;

const column = createDataTableColumnHelper<McpClient>();

const columns = [
  column.display({
    id: "client",
    header: "Client",
    cell: ({ row }) => {
      const client = row.original;
      return (
        <div className="flex max-w-sm flex-col gap-1 whitespace-normal">
          <span className="font-medium">{client.name}</span>
          <span className="font-mono text-xs break-all text-muted-foreground">
            {client.clientId}
          </span>
          <div className="flex flex-wrap gap-1">
            {client.verified ? <Badge variant="success">Verified</Badge> : null}
            {client.blockedAt === null ? null : <Badge variant="destructive">Blocked</Badge>}
          </div>
          {client.blockReason === null ? null : (
            <span className="text-xs text-muted-foreground">{`Blocked: ${client.blockReason}`}</span>
          )}
        </div>
      );
    },
  }),
  column.display({
    id: "type",
    header: "Registration",
    cell: ({ row }) => registrationTypeLabels[row.original.registrationType],
  }),
  column.display({
    id: "grants",
    header: "Live connections",
    cell: ({ row }) => <span className="font-mono">{String(row.original.liveGrants)}</span>,
  }),
  column.display({
    id: "used",
    header: "Last used",
    cell: ({ row }) =>
      row.original.lastUsedAt === null ? "Never" : formatDate(row.original.lastUsedAt),
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => {
      const client = row.original;
      return (
        <div className="flex flex-wrap gap-2">
          <ClientStateButton client={client} action={client.verified ? "unverify" : "verify"} />
          {client.blockedAt === null ? (
            <BlockClientDialog client={client} />
          ) : (
            <ClientStateButton client={client} action="unblock" />
          )}
        </div>
      );
    },
  }),
];

export function ClientsManager() {
  const [query, setQuery] = useState("");
  const [registrationType, setRegistrationType] = useState("");
  const [verified, setVerified] = useState("");
  const [blocked, setBlocked] = useState("");
  const debouncedQuery = useDebouncedValue(query, SEARCH_DEBOUNCE_MS);
  const filters = clientFiltersFrom({ query: debouncedQuery, registrationType, verified, blocked });
  const clients = useClients(filters);
  const rows = flattenCursorPages(clients.data?.pages);
  return (
    <div className="space-y-5">
      <div className="flex justify-end">
        <CreateClientDialog />
      </div>
      <FilterPanel
        label="Client filters"
        onClear={() => {
          setQuery("");
          setRegistrationType("");
          setVerified("");
          setBlocked("");
        }}
      >
        <TextFilter
          id="client-query"
          label="Search"
          type="search"
          value={query}
          onChange={setQuery}
        />
        <SelectFilter
          id="client-registration"
          label="Registration"
          value={registrationType}
          options={optionsFromValues(REGISTRATION_TYPES, registrationTypeLabels)}
          onChange={setRegistrationType}
        />
        <SelectFilter
          id="client-filter-verified"
          label="Verified"
          value={verified}
          options={BOOLEAN_OPTIONS}
          onChange={setVerified}
        />
        <SelectFilter
          id="client-filter-blocked"
          label="Blocked"
          value={blocked}
          options={BOOLEAN_OPTIONS}
          onChange={setBlocked}
        />
      </FilterPanel>
      <PagedTable
        caption="MCP clients"
        columns={columns}
        rows={rows}
        getRowId={(client) => client.id}
        isPending={clients.isPending}
        errorMessage={clients.isError ? adminIntegrationsErrorMessage(clients.error) : null}
        onRetry={() => {
          void clients.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={PlugIcon}
            title="No clients match"
            description="Clients appear here when an assistant registers or a user connects one. Clear the filters or create a client for an assistant that cannot register itself."
          />
        }
        hasNextPage={clients.hasNextPage}
        isFetchingNextPage={clients.isFetchingNextPage}
        fetchNextPage={clients.fetchNextPage}
      />
    </div>
  );
}
