"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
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
import { studioErrorMessage } from "@/features/studio/errors";
import { useRenameProjectFromList } from "@/features/studio/hooks/use-studio-projects";
import { renameFormSchema, type RenameFormValues } from "@/features/studio/schemas/studio.schema";
import type { StudioProjectSummary } from "@/features/studio/types/studio.types";

interface RenameProjectDialogProps {
  project: StudioProjectSummary;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function RenameProjectDialog({ project, open, onOpenChange }: RenameProjectDialogProps) {
  const rename = useRenameProjectFromList();
  const [failure, setFailure] = useState<string | null>(null);
  const form = useForm<RenameFormValues>({
    resolver: zodResolver(renameFormSchema),
    defaultValues: { name: project.name },
  });

  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await rename.mutateAsync({
        projectId: project.id,
        name: values.name.trim(),
        baseVersion: project.version,
      });
      onOpenChange(false);
    } catch (error) {
      setFailure(studioErrorMessage(error));
    }
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rename project</DialogTitle>
          <DialogDescription>The new name is saved as a version of the project.</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form
            noValidate
            aria-label="Rename project"
            className="space-y-4"
            onSubmit={(event) => {
              void submit(event);
            }}
          >
            <FormField
              control={form.control}
              name="name"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Project name</FormLabel>
                  <FormControl>
                    <Input autoComplete="off" {...field} />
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
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  onOpenChange(false);
                }}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={rename.isPending} aria-busy={rename.isPending}>
                Save name
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
