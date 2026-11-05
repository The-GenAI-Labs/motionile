"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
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
import { Textarea } from "@/components/ui/textarea";
import { adminModerationErrorMessage } from "@/features/admin-moderation/errors";
import { useReportAction } from "@/features/admin-moderation/hooks/use-admin-moderation";
import {
  actionCopy,
  actionFormSchema,
  type ActionFormValues,
  DEFAULT_LIMIT_HOURS,
  LIMIT_HOURS_MAX,
  RESOLUTION_MAX,
} from "@/features/admin-moderation/schemas/admin-moderation.schema";
import type { ReportActionKind } from "@/features/admin-moderation/types/admin-moderation.types";

interface ReportActionDialogProps {
  reportId: string;
  action: ReportActionKind;
}

function ActionForm({
  reportId,
  action,
  onDone,
}: ReportActionDialogProps & { onDone: () => void }) {
  const act = useReportAction();
  const [failure, setFailure] = useState<string | null>(null);
  const copy = actionCopy[action];
  const form = useForm<ActionFormValues>({
    resolver: zodResolver(actionFormSchema),
    defaultValues: { resolution: "", hours: String(DEFAULT_LIMIT_HOURS) },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await act.mutateAsync({
        reportId,
        action,
        resolution: values.resolution === "" ? null : values.resolution,
        hours: action === "apply-limits" && values.hours !== "" ? Number(values.hours) : null,
      });
      onDone();
    } catch (error) {
      setFailure(adminModerationErrorMessage(error));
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
        {action === "apply-limits" ? (
          <FormField
            control={form.control}
            name="hours"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Hours</FormLabel>
                <FormControl>
                  <Input
                    type="number"
                    inputMode="numeric"
                    min={1}
                    max={LIMIT_HOURS_MAX}
                    step={1}
                    {...field}
                  />
                </FormControl>
                <FormDescription>{`From 1 to ${String(LIMIT_HOURS_MAX)} hours.`}</FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
        ) : null}
        <FormField
          control={form.control}
          name="resolution"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Resolution (optional)</FormLabel>
              <FormControl>
                <Textarea rows={4} maxLength={RESOLUTION_MAX} {...field} />
              </FormControl>
              <FormDescription>
                Recorded in the audit log and, for actions against the owner, sent to them as the
                reason.
              </FormDescription>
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
            <Button type="button" variant="outline" disabled={act.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button
            type="submit"
            variant={copy.destructive ? "destructive" : "default"}
            disabled={act.isPending}
            aria-busy={act.isPending}
          >
            {act.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            {copy.label}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function ReportActionDialog({ reportId, action }: ReportActionDialogProps) {
  const [open, setOpen] = useState(false);
  const copy = actionCopy[action];
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={copy.destructive ? "destructive" : "outline"} size="sm">
          {copy.label}
        </Button>
      </DialogTrigger>
      <DialogContent role="alertdialog">
        <DialogHeader>
          <DialogTitle>{copy.title}</DialogTitle>
          <DialogDescription>{copy.description}</DialogDescription>
        </DialogHeader>
        {open ? (
          <ActionForm
            reportId={reportId}
            action={action}
            onDone={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
