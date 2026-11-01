"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { type Control, useForm } from "react-hook-form";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Form } from "@/components/ui/form";
import { SkillBodyField } from "@/features/skills/components/skill-body-field";
import { SkillFileManager } from "@/features/skills/components/skill-file-manager";
import { SkillFrontmatterFields } from "@/features/skills/components/skill-frontmatter-fields";
import { ValidationReportView } from "@/features/skills/components/validation-report-view";
import { skillErrorMessage, skillFieldErrors } from "@/features/skills/errors";
import { useSkillDraftValidation } from "@/features/skills/hooks/use-draft-validation";
import { useCreateSkill, useUpdateSkill } from "@/features/skills/hooks/use-skills";
import { skillsPaths } from "@/features/skills/paths";
import {
  skillFormSchema,
  type SkillFormValues,
  toSkillDraft,
} from "@/features/skills/schemas/skills.schema";
import type { SkillFile, UserSkillDetail } from "@/features/skills/types/skills.types";

interface SkillFormProps {
  initialValues: SkillFormValues;
  existingFiles: readonly SkillFile[];
  submitLabel: string;
  save: (values: SkillFormValues) => Promise<UserSkillDetail>;
  nameLocked: boolean;
}

function LiveValidation({ control }: { control: Control<SkillFormValues> }) {
  const validation = useSkillDraftValidation(control);
  return (
    <div aria-live="polite" className="space-y-2">
      {validation.isChecking ? (
        <p role="status" className="text-sm text-muted-foreground">
          Checking the skill...
        </p>
      ) : null}
      {validation.isFailed ? (
        <p role="alert" className="text-sm text-destructive">
          {skillErrorMessage(validation.error)}
        </p>
      ) : null}
      {validation.report === null ? null : (
        <ValidationReportView report={validation.report} label="Live validation" />
      )}
    </div>
  );
}

function SkillForm({
  initialValues,
  existingFiles,
  submitLabel,
  save,
  nameLocked,
}: SkillFormProps) {
  const router = useRouter();
  const [failure, setFailure] = useState<unknown>(null);
  const form = useForm<SkillFormValues>({
    resolver: zodResolver(skillFormSchema),
    defaultValues: initialValues,
  });
  const { isSubmitting } = form.formState;
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      const saved = await save(values);
      toast.success(`Saved ${saved.name}. The safety scan is running.`);
      router.push(skillsPaths.skill(saved.id));
    } catch (error) {
      setFailure(error);
    }
  });
  return (
    <Form {...form}>
      <form
        noValidate
        className="space-y-8"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <SkillFrontmatterFields nameLocked={nameLocked} />
        <SkillBodyField />
        <SkillFileManager existingFiles={existingFiles} />
        <LiveValidation control={form.control} />
        {failure === null ? null : (
          <div role="alert" className="space-y-1 text-sm text-destructive">
            <p>{skillErrorMessage(failure)}</p>
            <ul className="list-disc pl-5">
              {skillFieldErrors(failure).map((message) => (
                <li key={message}>{message}</li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex gap-3">
          <Button type="submit" disabled={isSubmitting} aria-busy={isSubmitting}>
            {isSubmitting ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            {submitLabel}
          </Button>
        </div>
      </form>
    </Form>
  );
}

export function NewSkillForm({ initialValues }: { initialValues: SkillFormValues }) {
  const create = useCreateSkill();
  return (
    <SkillForm
      initialValues={initialValues}
      existingFiles={[]}
      submitLabel="Create skill"
      nameLocked={false}
      save={(values) => create.mutateAsync(toSkillDraft(values))}
    />
  );
}

interface EditSkillFormProps {
  skillId: string;
  initialValues: SkillFormValues;
  existingFiles: readonly SkillFile[];
}

export function EditSkillForm({ skillId, initialValues, existingFiles }: EditSkillFormProps) {
  const update = useUpdateSkill(skillId);
  return (
    <SkillForm
      initialValues={initialValues}
      existingFiles={existingFiles}
      submitLabel="Save as new version"
      nameLocked
      save={(values) => update.mutateAsync(toSkillDraft(values))}
    />
  );
}
