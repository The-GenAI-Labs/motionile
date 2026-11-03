"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { HelpCircleIcon, Loader2Icon } from "lucide-react";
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
import { useResolveTarget } from "@/features/publishing/hooks/use-publication-actions";
import { publicationErrorMessage } from "@/features/publishing/publication-errors";
import {
  POST_LINK_MAX_CHARS,
  resolveFormSchema,
  type ResolveFormValues,
} from "@/features/publishing/schemas/publication.schema";

interface ResolveTargetDialogProps {
  publicationId: string;
  targetId: string;
  platformName: string;
}

function ResolveForm({
  publicationId,
  targetId,
  platformName,
  onDone,
}: ResolveTargetDialogProps & { onDone: () => void }) {
  const resolve = useResolveTarget(publicationId);
  const [failure, setFailure] = useState<unknown>(null);
  const form = useForm<ResolveFormValues>({
    resolver: zodResolver(resolveFormSchema),
    defaultValues: { url: "" },
  });

  const run = async (request: { outcome: "published"; url: string } | { outcome: "retry" }) => {
    setFailure(null);
    try {
      await resolve.mutateAsync({ targetId, request });
      onDone();
    } catch (error) {
      setFailure(error);
    }
  };

  const markPublished = form.handleSubmit((values) =>
    run({ outcome: "published", url: values.url }),
  );

  return (
    <Form {...form}>
      <form
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          void markPublished(event);
        }}
      >
        <FormField
          control={form.control}
          name="url"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Link to the post</FormLabel>
              <FormControl>
                <Input
                  type="url"
                  inputMode="url"
                  autoComplete="off"
                  placeholder="https://"
                  maxLength={POST_LINK_MAX_CHARS}
                  {...field}
                />
              </FormControl>
              <FormDescription>
                {`Open ${platformName}, find the post and paste its public link.`}
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {publicationErrorMessage(failure)}
          </p>
        )}
        <div className="space-y-2 rounded-lg border bg-surface p-3 text-sm text-subtle-foreground">
          <p>
            {`If the post is not on ${platformName}, retry instead. Retrying reserves the credits for this post again.`}
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={resolve.isPending}
            onClick={() => {
              void run({ outcome: "retry" });
            }}
          >
            Retry publishing
          </Button>
        </div>
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={resolve.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={resolve.isPending} aria-busy={resolve.isPending}>
            {resolve.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Mark as published
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function ResolveTargetDialog(props: ResolveTargetDialogProps) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" aria-label={`Resolve the ${props.platformName} outcome`}>
          <HelpCircleIcon aria-hidden="true" /> Resolve
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{`What happened to your ${props.platformName} post?`}</DialogTitle>
          <DialogDescription>
            {`${props.platformName} did not confirm whether the post went live, and Motionile could not find it. Check ${props.platformName} yourself and tell us.`}
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <ResolveForm
            {...props}
            onDone={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
