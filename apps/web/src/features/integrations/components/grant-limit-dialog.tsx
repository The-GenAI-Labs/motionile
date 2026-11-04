"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, PencilIcon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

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
import { Input } from "@/components/ui/input";
import { integrationsErrorMessage } from "@/features/integrations/errors";
import { useUpdateGrantLimit } from "@/features/integrations/hooks/use-integrations";
import {
  grantLimitFormSchema,
  type GrantLimitFormValues,
} from "@/features/integrations/schemas/integrations.schema";
import type { Grant } from "@/features/integrations/types/integrations.types";

interface GrantLimitFormProps {
  grant: Grant;
  maximum: number;
  onSaved: () => void;
}

function GrantLimitForm({ grant, maximum, onSaved }: GrantLimitFormProps) {
  const update = useUpdateGrantLimit();
  const [failure, setFailure] = useState<unknown>(null);
  const form = useForm<GrantLimitFormValues>({
    resolver: zodResolver(grantLimitFormSchema(maximum)),
    defaultValues: { dailyCreditLimit: String(grant.dailyCreditLimit) },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await update.mutateAsync({
        grantId: grant.id,
        dailyCreditLimit: Number(values.dailyCreditLimit),
      });
      onSaved();
    } catch (error) {
      setFailure(error);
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
          name="dailyCreditLimit"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Daily credit limit</FormLabel>
              <FormControl>
                <Input
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={maximum}
                  step={1}
                  {...field}
                />
              </FormControl>
              <FormDescription>
                {`Credits ${grant.clientName} may spend in any 24 hours, from 0 to ${String(maximum)}. 0 stops it from spending.`}
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {integrationsErrorMessage(failure)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={update.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={update.isPending} aria-busy={update.isPending}>
            {update.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Save limit
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function GrantLimitDialog({ grant, maximum }: { grant: Grant; maximum: number }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          aria-label={`Edit the daily limit of ${grant.clientName}`}
        >
          <PencilIcon aria-hidden="true" /> Edit
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{`Daily credit limit for ${grant.clientName}`}</DialogTitle>
          <DialogDescription>
            Spending through this connection stops once the limit is reached and starts again as
            older spending leaves the last 24 hours.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <GrantLimitForm
            grant={grant}
            maximum={maximum}
            onSaved={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
