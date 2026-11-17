"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Check, Pencil, X } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { studioErrorMessage } from "@/features/studio/errors";
import { renameFormSchema, type RenameFormValues } from "@/features/studio/schemas/studio.schema";

interface ProjectTitleProps {
  name: string;
  disabled: boolean;
  onRename: (name: string) => Promise<void>;
}

export function ProjectTitle({ name, disabled, onRename }: ProjectTitleProps) {
  const [editing, setEditing] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const form = useForm<RenameFormValues>({
    resolver: zodResolver(renameFormSchema),
    defaultValues: { name },
  });

  const stop = () => {
    setEditing(false);
    setRefusal(null);
    form.clearErrors();
  };

  const submit = form.handleSubmit(async (values) => {
    const next = values.name.trim();
    if (next === name) {
      stop();
      return;
    }
    setRefusal(null);
    try {
      await onRename(next);
      stop();
    } catch (error) {
      setRefusal(studioErrorMessage(error));
    }
  });

  if (!editing) {
    return (
      <div className="flex min-w-0 items-center gap-1">
        <h1 className="truncate text-sm font-semibold">{name}</h1>
        <Button
          variant="ghost"
          size="icon-sm"
          disabled={disabled}
          onClick={() => {
            form.reset({ name });
            setEditing(true);
          }}
        >
          <Pencil aria-hidden="true" />
          <span className="sr-only">Rename project</span>
        </Button>
      </div>
    );
  }

  const problem = form.formState.errors.name?.message ?? refusal ?? undefined;
  return (
    <form
      noValidate
      aria-label="Rename project"
      className="flex min-w-0 items-center gap-1"
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <h1 className="sr-only">{name}</h1>
      <label htmlFor="studio-project-name" className="sr-only">
        Project name
      </label>
      <Input
        id="studio-project-name"
        autoFocus
        autoComplete="off"
        className="h-8 w-56"
        aria-invalid={problem === undefined ? undefined : true}
        aria-describedby={problem === undefined ? undefined : "studio-project-name-error"}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            stop();
          }
        }}
        {...form.register("name")}
      />
      <Button type="submit" variant="ghost" size="icon-sm">
        <Check aria-hidden="true" />
        <span className="sr-only">Save name</span>
      </Button>
      <Button type="button" variant="ghost" size="icon-sm" onClick={stop}>
        <X aria-hidden="true" />
        <span className="sr-only">Cancel renaming</span>
      </Button>
      {problem === undefined ? null : (
        <p id="studio-project-name-error" role="alert" className="text-xs text-destructive">
          {problem}
        </p>
      )}
    </form>
  );
}
