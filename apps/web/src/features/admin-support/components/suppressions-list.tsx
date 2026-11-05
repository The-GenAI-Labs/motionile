"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, MailXIcon, PlusIcon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { FilterPanel, TextFilter } from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { adminSupportErrorMessage } from "@/features/admin-support/errors";
import {
  useCreateSuppression,
  useDeleteSuppression,
  useSuppressions,
} from "@/features/admin-support/hooks/use-admin-support";
import {
  buildSuppressionInput,
  SUPPRESSION_NOTE_MAX,
  suppressionFiltersFrom,
  suppressionFormSchema,
  type SuppressionFormValues,
  suppressionReasonLabels,
} from "@/features/admin-support/schemas/admin-support.schema";
import type { Suppression } from "@/features/admin-support/types/admin-support.types";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { flattenCursorPages } from "@/lib/api/pagination";
import { useDebouncedValue } from "@/lib/hooks/use-debounced-value";
import { formatDateTime } from "@/lib/utils/format";

const SEARCH_DEBOUNCE_MS = 300;

function RemoveSuppressionButton({ suppression }: { suppression: Suppression }) {
  const remove = useDeleteSuppression();
  const [error, setError] = useState<string | null>(null);
  return (
    <ConfirmDialog
      title={`Remove ${suppression.email} from the suppression list?`}
      description="Motionile will send email to this address again. Only do this when the owner confirmed the address works and wants email."
      confirmLabel="Remove"
      destructive
      error={error}
      onConfirm={async () => {
        try {
          setError(null);
          await remove.mutateAsync(suppression.id);
        } catch (failure) {
          setError(adminSupportErrorMessage(failure));
          throw failure;
        }
      }}
      trigger={
        <Button variant="outline" size="sm" aria-label={`Remove ${suppression.email}`}>
          Remove
        </Button>
      }
    />
  );
}

function AddSuppressionForm({ onAdded }: { onAdded: () => void }) {
  const create = useCreateSuppression();
  const [failure, setFailure] = useState<string | null>(null);
  const form = useForm<SuppressionFormValues>({
    resolver: zodResolver(suppressionFormSchema),
    defaultValues: { email: "", note: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await create.mutateAsync(buildSuppressionInput(values));
      onAdded();
    } catch (error) {
      setFailure(adminSupportErrorMessage(error));
    }
  });
  return (
    <Form {...form}>
      <form
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <FormField
          control={form.control}
          name="email"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Email address</FormLabel>
              <FormControl>
                <Input type="email" autoComplete="off" {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="note"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Note (optional)</FormLabel>
              <FormControl>
                <Input maxLength={SUPPRESSION_NOTE_MAX} {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={create.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={create.isPending} aria-busy={create.isPending}>
            {create.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Suppress address
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

function AddSuppressionDialog() {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <PlusIcon aria-hidden="true" /> Suppress an address
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Suppress an email address</DialogTitle>
          <DialogDescription>
            Motionile stops sending any email to this address until it is removed from the list.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <AddSuppressionForm
            onAdded={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

const column = createDataTableColumnHelper<Suppression>();

const buildColumns = (canManage: boolean) => [
  column.display({
    id: "email",
    header: "Email",
    cell: ({ row }) => <span className="font-mono text-xs">{row.original.email}</span>,
  }),
  column.display({
    id: "reason",
    header: "Reason",
    cell: ({ row }) => suppressionReasonLabels[row.original.reason],
  }),
  column.display({
    id: "created",
    header: "Since",
    cell: ({ row }) => formatDateTime(row.original.createdAt),
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (canManage ? <RemoveSuppressionButton suppression={row.original} /> : null),
  }),
];

export function SuppressionsList() {
  const permissions = usePermissions();
  const canManage = permissions.can("moderation.manage");
  const [search, setSearch] = useState("");
  const debounced = useDebouncedValue(search, SEARCH_DEBOUNCE_MS);
  const filters = suppressionFiltersFrom(debounced);
  const suppressions = useSuppressions(filters);
  const rows = flattenCursorPages(suppressions.data?.pages);
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <p className="max-w-2xl text-sm text-muted-foreground">
          Addresses that bounced, complained or were added by an admin. Motionile never emails them.
          {canManage ? "" : " Removing an address needs the moderation permission."}
        </p>
        {canManage ? <AddSuppressionDialog /> : null}
      </div>
      <FilterPanel
        label="Suppression filters"
        onClear={() => {
          setSearch("");
        }}
      >
        <TextFilter
          id="suppression-search"
          label="Search email"
          type="search"
          value={search}
          onChange={setSearch}
        />
      </FilterPanel>
      <PagedTable
        caption="Email suppressions"
        columns={buildColumns(canManage)}
        rows={rows}
        getRowId={(suppression) => suppression.id}
        isPending={suppressions.isPending}
        errorMessage={suppressions.isError ? adminSupportErrorMessage(suppressions.error) : null}
        onRetry={() => {
          void suppressions.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={MailXIcon}
            title="No suppressed addresses"
            description={
              filters.search === undefined
                ? "Bounces and complaints reported by Amazon SES appear here automatically."
                : "No suppressed address matches this search."
            }
          />
        }
        hasNextPage={suppressions.hasNextPage}
        isFetchingNextPage={suppressions.isFetchingNextPage}
        fetchNextPage={suppressions.fetchNextPage}
      />
    </div>
  );
}
