"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, ShieldCheckIcon } from "lucide-react";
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
import { Textarea } from "@/components/ui/textarea";
import { adminSkillReviewErrorMessage } from "@/features/admin-skill-reviews/errors";
import { useOverrideVersion } from "@/features/admin-skill-reviews/hooks/use-flagged-versions";
import type {
  FlaggedVersion,
  ReleasedVersion,
} from "@/features/admin-skill-reviews/types/admin-skill-reviews.types";
import {
  REVIEW_REASON_MAX,
  reviewReasonSchema,
  type ReviewReasonValues,
} from "@/features/skills/schemas/skills.schema";

interface OverrideFormProps {
  item: FlaggedVersion;
  onReleased: (released: ReleasedVersion) => void;
}

function OverrideForm({ item, onReleased }: OverrideFormProps) {
  const override = useOverrideVersion();
  const [failure, setFailure] = useState<unknown>(null);
  const form = useForm<ReviewReasonValues>({
    resolver: zodResolver(reviewReasonSchema),
    defaultValues: { reason: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      const result = await override.mutateAsync({
        versionId: item.versionId,
        reason: values.reason,
      });
      onReleased({ slug: item.slug, version: result.version, activated: result.activated });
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
          name="reason"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Reason for releasing</FormLabel>
              <FormControl>
                <Textarea rows={4} maxLength={REVIEW_REASON_MAX} {...field} />
              </FormControl>
              <FormDescription>
                Recorded in the audit log. Say what you checked and why the flag is a false
                positive.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {adminSkillReviewErrorMessage(failure)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={override.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={override.isPending} aria-busy={override.isPending}>
            {override.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Release version
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function OverrideDialog({ item, onReleased }: OverrideFormProps) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          aria-label={`Override ${item.slug} version ${String(item.version)}`}
        >
          <ShieldCheckIcon aria-hidden="true" /> Override
        </Button>
      </DialogTrigger>
      <DialogContent role="alertdialog">
        <DialogHeader>
          <DialogTitle>{`Release ${item.slug} version ${String(item.version)}?`}</DialogTitle>
          <DialogDescription>
            The flagged version becomes usable by its owner, and becomes the version in use when it
            is newer than the current one. The override is audited with your reason.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <OverrideForm
            item={item}
            onReleased={(released) => {
              setOpen(false);
              onReleased(released);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
