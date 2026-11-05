"use client";

import { InboxIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { FilterPanel, optionsFromValues, SelectFilter } from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { adminSupportErrorMessage } from "@/features/admin-support/errors";
import { useMessages } from "@/features/admin-support/hooks/use-admin-support";
import { adminSupportPaths } from "@/features/admin-support/paths";
import {
  CONTACT_STATUSES,
  contactStatusLabels,
  messageFiltersFrom,
} from "@/features/admin-support/schemas/admin-support.schema";
import type { ContactMessage } from "@/features/admin-support/types/admin-support.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDateTime } from "@/lib/utils/format";

const column = createDataTableColumnHelper<ContactMessage>();

const columns = [
  column.display({
    id: "subject",
    header: "Subject",
    cell: ({ row }) => (
      <Link
        href={adminSupportPaths.message(row.original.id)}
        className="block max-w-md truncate rounded-sm font-medium underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
      >
        {row.original.subject}
      </Link>
    ),
  }),
  column.display({
    id: "from",
    header: "From",
    cell: ({ row }) => (
      <div className="flex flex-col">
        <span>{row.original.name}</span>
        <span className="text-xs text-muted-foreground">{row.original.email}</span>
      </div>
    ),
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => (
      <Badge variant={row.original.status === "new" ? "default" : "outline"}>
        {contactStatusLabels[row.original.status]}
      </Badge>
    ),
  }),
  column.display({
    id: "received",
    header: "Received",
    cell: ({ row }) => formatDateTime(row.original.createdAt),
  }),
];

export function MessagesInbox() {
  const [status, setStatus] = useState("new");
  const filters = messageFiltersFrom(status);
  const messages = useMessages(filters);
  const rows = flattenCursorPages(messages.data?.pages);
  return (
    <div className="space-y-5">
      <FilterPanel
        label="Message filters"
        onClear={() => {
          setStatus("");
        }}
      >
        <SelectFilter
          id="message-status"
          label="Status"
          value={status}
          options={optionsFromValues(CONTACT_STATUSES, contactStatusLabels)}
          onChange={setStatus}
        />
      </FilterPanel>
      <PagedTable
        caption="Contact messages"
        columns={columns}
        rows={rows}
        getRowId={(message) => message.id}
        isPending={messages.isPending}
        errorMessage={messages.isError ? adminSupportErrorMessage(messages.error) : null}
        onRetry={() => {
          void messages.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={InboxIcon}
            title="No messages here"
            description={
              status === "new"
                ? "Every message has been handled. Messages sent through the contact page appear here."
                : "No message matches this filter. Clear it to see every message."
            }
          />
        }
        hasNextPage={messages.hasNextPage}
        isFetchingNextPage={messages.isFetchingNextPage}
        fetchNextPage={messages.fetchNextPage}
      />
    </div>
  );
}
