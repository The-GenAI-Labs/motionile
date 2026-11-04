"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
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
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Textarea } from "@/components/ui/textarea";
import { adminIntegrationsErrorMessage } from "@/features/admin-integrations/errors";
import {
  useBlockClient,
  useChangeClientState,
} from "@/features/admin-integrations/hooks/use-admin-integrations";
import {
  BLOCK_REASON_MAX,
  blockFormSchema,
  type BlockFormValues,
} from "@/features/admin-integrations/schemas/admin-integrations.schema";
import type {
  ClientStateAction,
  McpClient,
} from "@/features/admin-integrations/types/admin-integrations.types";

function BlockClientForm({ client, onDone }: { client: McpClient; onDone: () => void }) {
  const block = useBlockClient();
  const [failure, setFailure] = useState<string | null>(null);
  const form = useForm<BlockFormValues>({
    resolver: zodResolver(blockFormSchema),
    defaultValues: { reason: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await block.mutateAsync({ clientPk: client.id, reason: values.reason });
      onDone();
    } catch (error) {
      setFailure(adminIntegrationsErrorMessage(error));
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
          name="reason"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Reason</FormLabel>
              <FormControl>
                <Textarea rows={3} maxLength={BLOCK_REASON_MAX} {...field} />
              </FormControl>
              <FormDescription>Recorded in the audit log.</FormDescription>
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
            <Button type="button" variant="outline" disabled={block.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button
            type="submit"
            variant="destructive"
            disabled={block.isPending}
            aria-busy={block.isPending}
          >
            {block.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Block client
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function BlockClientDialog({ client }: { client: McpClient }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="destructive" size="sm" aria-label={`Block ${client.name}`}>
          Block
        </Button>
      </DialogTrigger>
      <DialogContent role="alertdialog">
        <DialogHeader>
          <DialogTitle>{`Block ${client.name}?`}</DialogTitle>
          <DialogDescription>
            {`Its ${String(client.liveGrants)} live connections stop working at once, and nobody can connect it again until you unblock it.`}
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <BlockClientForm
            client={client}
            onDone={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

const stateCopy: Readonly<
  Record<ClientStateAction, { label: string; title: string; description: string }>
> = {
  unblock: {
    label: "Unblock",
    title: "Unblock this client?",
    description: "People can connect it again. Connections revoked by the block stay revoked.",
  },
  verify: {
    label: "Verify",
    title: "Mark this client as verified?",
    description:
      "The consent screen shows it as verified by Motionile instead of warning the user. Only verify clients whose publisher you confirmed.",
  },
  unverify: {
    label: "Unverify",
    title: "Remove the verified mark?",
    description: "The consent screen warns users that Motionile has not verified this client.",
  },
};

export function ClientStateButton({
  client,
  action,
}: {
  client: McpClient;
  action: ClientStateAction;
}) {
  const change = useChangeClientState();
  const [error, setError] = useState<string | null>(null);
  const copy = stateCopy[action];
  return (
    <ConfirmDialog
      title={copy.title}
      description={copy.description}
      confirmLabel={copy.label}
      error={error}
      onConfirm={async () => {
        try {
          setError(null);
          await change.mutateAsync({ clientPk: client.id, action });
        } catch (failure) {
          setError(adminIntegrationsErrorMessage(failure));
          throw failure;
        }
      }}
      trigger={
        <Button variant="outline" size="sm" aria-label={`${copy.label} ${client.name}`}>
          {copy.label}
        </Button>
      }
    />
  );
}
