"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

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
import { adminSafetyErrorMessage } from "@/features/admin-safety/errors";
import { useResolveSafetyReview } from "@/features/admin-safety/hooks/use-admin-safety";
import {
  NOTES_MAX,
  resolutionFormSchema,
  type ResolutionFormValues,
} from "@/features/admin-safety/schemas/admin-safety.schema";
import type { ReviewOutcome } from "@/features/admin-safety/types/admin-safety.types";

export const outcomeCopy = {
  approve: {
    label: "Approve",
    title: "Approve this content?",
    description:
      "The content is allowed. A video waiting on this review continues from where it stopped.",
    done: "Review approved",
  },
  reject: {
    label: "Reject",
    title: "Reject this content?",
    description:
      "The content stays refused. A video waiting on this review stops and its credits are returned to the owner.",
    done: "Review rejected",
  },
} as const satisfies Record<
  ReviewOutcome,
  { label: string; title: string; description: string; done: string }
>;

interface ResolveFormProps {
  reviewId: string;
  outcome: ReviewOutcome;
  onDone: () => void;
}

function ResolveForm({ reviewId, outcome, onDone }: ResolveFormProps) {
  const resolve = useResolveSafetyReview();
  const [failure, setFailure] = useState<string | null>(null);
  const copy = outcomeCopy[outcome];
  const form = useForm<ResolutionFormValues>({
    resolver: zodResolver(resolutionFormSchema),
    defaultValues: { notes: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await resolve.mutateAsync({
        reviewId,
        outcome,
        notes: values.notes === "" ? null : values.notes,
      });
      toast.success(copy.done);
      onDone();
    } catch (error) {
      setFailure(adminSafetyErrorMessage(error));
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
          name="notes"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Notes (optional)</FormLabel>
              <FormControl>
                <Textarea rows={4} maxLength={NOTES_MAX} {...field} />
              </FormControl>
              <FormDescription>
                Kept with the review for other reviewers. Never sent to the user or written to the
                audit log.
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
            <Button type="button" variant="outline" disabled={resolve.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button
            type="submit"
            variant={outcome === "reject" ? "destructive" : "default"}
            disabled={resolve.isPending}
            aria-busy={resolve.isPending}
          >
            {resolve.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            {copy.label}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

interface ResolveReviewDialogProps {
  reviewId: string;
  outcome: ReviewOutcome;
}

export function ResolveReviewDialog({ reviewId, outcome }: ResolveReviewDialogProps) {
  const [open, setOpen] = useState(false);
  const copy = outcomeCopy[outcome];
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={outcome === "reject" ? "destructive" : "default"} size="sm">
          {copy.label}
        </Button>
      </DialogTrigger>
      <DialogContent role="alertdialog">
        <DialogHeader>
          <DialogTitle>{copy.title}</DialogTitle>
          <DialogDescription>{copy.description}</DialogDescription>
        </DialogHeader>
        {open ? (
          <ResolveForm
            reviewId={reviewId}
            outcome={outcome}
            onDone={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
