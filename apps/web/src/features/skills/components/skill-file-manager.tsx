"use client";

import { FilePlusIcon, Trash2Icon } from "lucide-react";
import { useId, useState } from "react";
import { useFieldArray, useFormContext, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  allowedFileTypesLabel,
  filePathProblem,
  formatBytes,
  SKILL_MAX_FILE_BYTES,
  SKILL_MAX_FILES,
  SKILL_MAX_TOTAL_BYTES,
  type SkillFormValues,
  textFileAccept,
  utf8Length,
} from "@/features/skills/schemas/skills.schema";
import type { SkillFile } from "@/features/skills/types/skills.types";

interface SkillFileManagerProps {
  existingFiles: readonly SkillFile[];
}

const removeLabel = (path: string | undefined, index: number): string =>
  path === undefined || path === "" ? String(index + 1) : path;

const foldedPath = (path: string): string => path.normalize("NFKC").toLowerCase();

const loadProblemFor = (file: File, occupied: number): string | null => {
  const problem = filePathProblem(file.name);
  if (problem !== null) {
    return `${file.name}: ${problem}`;
  }
  if (file.size > SKILL_MAX_FILE_BYTES) {
    return `${file.name}: This file is larger than ${formatBytes(SKILL_MAX_FILE_BYTES)}.`;
  }
  if (occupied >= SKILL_MAX_FILES) {
    return `${file.name}: A skill has at most ${String(SKILL_MAX_FILES)} files.`;
  }
  return null;
};

export function SkillFileManager({ existingFiles }: SkillFileManagerProps) {
  const form = useFormContext<SkillFormValues>();
  const { fields, append, remove } = useFieldArray({ control: form.control, name: "files" });
  const files = useWatch({ control: form.control, name: "files" });
  const keepFiles = useWatch({ control: form.control, name: "keepFiles" });
  const [loadProblem, setLoadProblem] = useState<string | null>(null);
  const uploadId = useId();
  const replaced = new Set(files.map((file) => foldedPath(file.path)));
  const keptCount = keepFiles.filter((path) => !replaced.has(foldedPath(path))).length;
  const count = files.length + keptCount;
  const arrayError = form.formState.errors.files;
  const arrayMessage = arrayError?.root?.message ?? arrayError?.message;

  const loadFromDevice = async (selected: FileList | null) => {
    setLoadProblem(null);
    if (selected === null) {
      return;
    }
    const problems: string[] = [];
    let occupied = count;
    for (const file of selected) {
      const problem = loadProblemFor(file, occupied);
      if (problem === null) {
        append({ path: file.name, content: await file.text() });
        occupied += 1;
      } else {
        problems.push(problem);
      }
    }
    setLoadProblem(problems.length === 0 ? null : problems.join(" "));
  };

  return (
    <section aria-labelledby="skill-files-heading" className="space-y-4">
      <div className="space-y-1">
        <h2 id="skill-files-heading" className="text-sm font-medium">
          Reference files
        </h2>
        <p className="text-sm text-muted-foreground">
          {`Optional text the model can read next to the instructions. Allowed: ${allowedFileTypesLabel}. At most ${String(SKILL_MAX_FILES)} files, ${formatBytes(SKILL_MAX_FILE_BYTES)} each and ${formatBytes(SKILL_MAX_TOTAL_BYTES)} in total. Images arrive through import.`}
        </p>
        <p className="font-mono text-sm" aria-live="polite">
          {`${String(count)} / ${String(SKILL_MAX_FILES)} files`}
        </p>
      </div>
      {existingFiles.length === 0 ? null : (
        <fieldset className="space-y-2 rounded-md border p-3">
          <legend className="px-1 text-sm font-medium">Files in the current version</legend>
          <p className="text-sm text-muted-foreground">
            Untick a file to remove it from the new version. To change a file, remove it and add one
            with the same path.
          </p>
          <ul className="space-y-2">
            {existingFiles.map((file) => {
              const overridden = replaced.has(foldedPath(file.path));
              return (
                <li key={file.path} className="flex items-center gap-3 text-sm">
                  <Checkbox
                    checked={keepFiles.includes(file.path) && !overridden}
                    disabled={overridden}
                    aria-label={`Keep ${file.path}`}
                    onCheckedChange={(next) => {
                      form.setValue(
                        "keepFiles",
                        next === true
                          ? [...keepFiles, file.path]
                          : keepFiles.filter((path) => path !== file.path),
                        { shouldDirty: true },
                      );
                    }}
                  />
                  <span className="font-mono">{file.path}</span>
                  <span className="text-muted-foreground">
                    {file.contentType} · {formatBytes(file.sizeBytes)}
                    {overridden ? " · replaced by a new file" : ""}
                  </span>
                </li>
              );
            })}
          </ul>
        </fieldset>
      )}
      <ul className="space-y-4">
        {fields.map((field, index) => (
          <li key={field.id} className="space-y-3 rounded-md border p-3">
            <FormField
              control={form.control}
              name={`files.${index}.path`}
              render={({ field: path }) => (
                <FormItem>
                  <FormLabel>{`File path ${String(index + 1)}`}</FormLabel>
                  <FormControl>
                    <Input
                      autoComplete="off"
                      spellCheck={false}
                      placeholder="examples/pacing.md"
                      className="font-mono"
                      {...path}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name={`files.${index}.content`}
              render={({ field: content }) => (
                <FormItem>
                  <FormLabel>{`File contents ${String(index + 1)}`}</FormLabel>
                  <FormControl>
                    <Textarea rows={6} spellCheck={false} className="font-mono" {...content} />
                  </FormControl>
                  <p className="font-mono text-xs text-muted-foreground">
                    {formatBytes(utf8Length(content.value))}
                  </p>
                  <FormMessage />
                </FormItem>
              )}
            />
            <Button
              type="button"
              variant="outline"
              size="sm"
              aria-label={`Remove file ${removeLabel(files[index]?.path, index)}`}
              onClick={() => {
                remove(index);
              }}
            >
              <Trash2Icon aria-hidden="true" /> Remove
            </Button>
          </li>
        ))}
      </ul>
      {arrayMessage === undefined ? null : (
        <p role="alert" className="text-sm text-destructive">
          {arrayMessage}
        </p>
      )}
      {loadProblem === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {loadProblem}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          variant="outline"
          disabled={count >= SKILL_MAX_FILES}
          onClick={() => {
            append({ path: "", content: "" });
          }}
        >
          <FilePlusIcon aria-hidden="true" /> Add file
        </Button>
        <div className="flex items-center gap-2">
          <Label htmlFor={uploadId} className="text-sm text-muted-foreground">
            Load from your device
          </Label>
          <Input
            id={uploadId}
            type="file"
            multiple
            accept={textFileAccept}
            className="w-auto"
            disabled={count >= SKILL_MAX_FILES}
            onChange={(event) => {
              void loadFromDevice(event.target.files);
              event.target.value = "";
            }}
          />
        </div>
      </div>
    </section>
  );
}
