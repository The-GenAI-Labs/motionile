"use client";

import { PlugZapIcon, ShieldCheckIcon, TriangleAlertIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { GrantLimitDialog } from "@/features/integrations/components/grant-limit-dialog";
import { ScopeList } from "@/features/integrations/components/scope-list";
import { integrationsErrorMessage } from "@/features/integrations/errors";
import {
  useDailyLimitBounds,
  useGrants,
  useRevokeGrant,
} from "@/features/integrations/hooks/use-integrations";
import { MCP_GUIDE_PATH } from "@/features/integrations/schemas/integrations.schema";
import type { Grant } from "@/features/integrations/types/integrations.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatCredits, formatDate } from "@/lib/utils/format";

function RevokeGrantButton({ grant }: { grant: Grant }) {
  const revoke = useRevokeGrant();
  const [error, setError] = useState<string | null>(null);
  return (
    <ConfirmDialog
      title={`Disconnect ${grant.clientName}?`}
      description={`${grant.clientName} loses access to your Motionile account at once. Videos it already started keep running. You can connect it again later.`}
      confirmLabel="Disconnect"
      destructive
      error={error}
      onOpenChange={() => {
        setError(null);
      }}
      onConfirm={async () => {
        try {
          await revoke.mutateAsync(grant.id);
        } catch (failure) {
          setError(integrationsErrorMessage(failure));
          throw failure;
        }
      }}
      trigger={
        <Button variant="outline" size="sm" aria-label={`Disconnect ${grant.clientName}`}>
          Disconnect
        </Button>
      }
    />
  );
}

const column = createDataTableColumnHelper<Grant>();

const buildColumns = (maximum: number) => [
  column.display({
    id: "client",
    header: "Client",
    cell: ({ row }) => {
      const grant = row.original;
      return (
        <div className="flex flex-col gap-1 whitespace-normal">
          <span className="font-medium">{grant.clientName}</span>
          {grant.clientHost === null ? null : (
            <span className="font-mono text-xs text-muted-foreground">{grant.clientHost}</span>
          )}
          {grant.verified ? (
            <Badge variant="success">
              <ShieldCheckIcon aria-hidden="true" /> Verified
            </Badge>
          ) : (
            <Badge variant="outline">
              <TriangleAlertIcon aria-hidden="true" /> Unverified
            </Badge>
          )}
        </div>
      );
    },
  }),
  column.display({
    id: "scopes",
    header: "Permissions",
    cell: ({ row }) => (
      <ScopeList scopes={row.original.scopes} label={`Permissions of ${row.original.clientName}`} />
    ),
  }),
  column.display({
    id: "limit",
    header: "Daily limit",
    cell: ({ row }) => (
      <div className="flex items-center gap-1">
        <span className="font-mono">{formatCredits(row.original.dailyCreditLimit)}</span>
        <GrantLimitDialog grant={row.original} maximum={maximum} />
      </div>
    ),
  }),
  column.display({
    id: "connected",
    header: "Connected",
    cell: ({ row }) => formatDate(row.original.connectedAt),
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
    cell: ({ row }) => <RevokeGrantButton grant={row.original} />,
  }),
];

export function ConnectedClients() {
  const grants = useGrants();
  const { maximum } = useDailyLimitBounds();
  const rows = flattenCursorPages(grants.data?.pages);
  return (
    <section aria-labelledby="connected-clients-title" className="space-y-4">
      <div className="space-y-1">
        <h2 id="connected-clients-title" className="text-xl font-semibold">
          Connected assistants
        </h2>
        <p className="text-sm text-muted-foreground">
          Claude, ChatGPT and other MCP clients you allowed to use your account. Each one only has
          the permissions you approved.
        </p>
      </div>
      <PagedTable
        caption="Connected assistants"
        columns={buildColumns(maximum)}
        rows={rows}
        getRowId={(grant) => grant.id}
        isPending={grants.isPending}
        errorMessage={grants.isError ? integrationsErrorMessage(grants.error) : null}
        onRetry={() => {
          void grants.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={PlugZapIcon}
            title="No assistants connected"
            description="Add Motionile as a connector in Claude or ChatGPT, then approve the connection here in Motionile."
            action={
              <Button asChild variant="outline">
                <Link href={MCP_GUIDE_PATH}>See how to connect</Link>
              </Button>
            }
          />
        }
        hasNextPage={grants.hasNextPage}
        isFetchingNextPage={grants.isFetchingNextPage}
        fetchNextPage={grants.fetchNextPage}
      />
    </section>
  );
}
