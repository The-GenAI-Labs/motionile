"use client";

import { KeyRoundIcon } from "lucide-react";
import { useState } from "react";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CreateApiKeyDialog } from "@/features/integrations/components/create-api-key-dialog";
import { ScopeList } from "@/features/integrations/components/scope-list";
import { integrationsErrorMessage } from "@/features/integrations/errors";
import { useApiKeys, useRevokeApiKey } from "@/features/integrations/hooks/use-integrations";
import type { ApiKey } from "@/features/integrations/types/integrations.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatCredits, formatDate } from "@/lib/utils/format";

function RevokeApiKeyButton({ apiKey }: { apiKey: ApiKey }) {
  const revoke = useRevokeApiKey();
  const [error, setError] = useState<string | null>(null);
  return (
    <ConfirmDialog
      title={`Revoke the key "${apiKey.name}"?`}
      description="Anything that uses this key stops working at once. This cannot be undone; create a new key if you need one again."
      confirmLabel="Revoke key"
      destructive
      error={error}
      onOpenChange={() => {
        setError(null);
      }}
      onConfirm={async () => {
        try {
          await revoke.mutateAsync(apiKey.id);
        } catch (failure) {
          setError(integrationsErrorMessage(failure));
          throw failure;
        }
      }}
      trigger={
        <Button variant="outline" size="sm" aria-label={`Revoke the key ${apiKey.name}`}>
          Revoke
        </Button>
      }
    />
  );
}

const column = createDataTableColumnHelper<ApiKey>();

const columns = [
  column.display({
    id: "name",
    header: "Name",
    cell: ({ row }) => (
      <div className="flex flex-col gap-1">
        <span className="font-medium">{row.original.name}</span>
        <span className="font-mono text-xs text-muted-foreground">{`${row.original.prefix}_…`}</span>
      </div>
    ),
  }),
  column.display({
    id: "scopes",
    header: "Permissions",
    cell: ({ row }) => (
      <ScopeList scopes={row.original.scopes} label={`Permissions of ${row.original.name}`} />
    ),
  }),
  column.display({
    id: "limit",
    header: "Daily limit",
    cell: ({ row }) =>
      row.original.dailyCreditLimit === null ? (
        "Default"
      ) : (
        <span className="font-mono">{formatCredits(row.original.dailyCreditLimit)}</span>
      ),
  }),
  column.display({
    id: "used",
    header: "Last used",
    cell: ({ row }) =>
      row.original.lastUsedAt === null ? "Never" : formatDate(row.original.lastUsedAt),
  }),
  column.display({
    id: "expires",
    header: "Expires",
    cell: ({ row }) => {
      const key = row.original;
      if (key.expired) {
        return <Badge variant="destructive">Expired</Badge>;
      }
      return key.expiresAt === null ? "Never" : formatDate(key.expiresAt);
    },
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => <RevokeApiKeyButton apiKey={row.original} />,
  }),
];

export function ApiKeysSection() {
  const keys = useApiKeys();
  const rows = flattenCursorPages(keys.data?.pages);
  return (
    <section aria-labelledby="api-keys-title" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="space-y-1">
          <h2 id="api-keys-title" className="text-xl font-semibold">
            API keys
          </h2>
          <p className="max-w-2xl text-sm text-muted-foreground">
            For your own scripts and MCP clients that accept a bearer token. Keys work only with the
            Motionile MCP server and only with the permissions you give them.
          </p>
        </div>
        <CreateApiKeyDialog />
      </div>
      <PagedTable
        caption="API keys"
        columns={columns}
        rows={rows}
        getRowId={(key) => key.id}
        isPending={keys.isPending}
        errorMessage={keys.isError ? integrationsErrorMessage(keys.error) : null}
        onRetry={() => {
          void keys.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={KeyRoundIcon}
            title="No API keys"
            description="Create a key with Create API key above when a script or tool needs to use Motionile."
          />
        }
        hasNextPage={keys.hasNextPage}
        isFetchingNextPage={keys.isFetchingNextPage}
        fetchNextPage={keys.fetchNextPage}
      />
    </section>
  );
}
