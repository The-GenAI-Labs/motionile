"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, PlusIcon, Trash2Icon } from "lucide-react";
import { useId, useState } from "react";
import { get, useFieldArray, useForm, type UseFormReturn, useWatch } from "react-hook-form";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Form } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { DetailList, DetailSection } from "@/features/admin-billing/components/detail-section";
import { adminSafetyErrorMessage } from "@/features/admin-safety/errors";
import {
  useSafetySettings,
  useUpdateSafetySettings,
} from "@/features/admin-safety/hooks/use-admin-safety";
import {
  DEFAULT_SUBJECT,
  failClosedCheck,
  failClosedKeys,
  failClosedLabels,
  FIRST_OVERRIDE_SUBJECT,
  INJECTION_MODELS,
  INJECTION_THRESHOLD_MIN,
  injectionModelLabels,
  MILLI_MAX,
  REVIEW_HOLD_HOURS_MAX,
  REVIEW_HOLD_HOURS_MIN,
  settingsFormSchema,
  type SettingsFormValues,
  settingsFormValues,
  SUBJECT_TYPES,
  subjectLabel,
  subjectTypeLabels,
  toSettingsUpdate,
} from "@/features/admin-safety/schemas/admin-safety.schema";
import type { SafetySettings } from "@/features/admin-safety/types/admin-safety.types";

type SettingsForm = UseFormReturn<SettingsFormValues>;

const errorOf = (form: SettingsForm, path: string): string | undefined =>
  (get(form.formState.errors, path) as { message?: string } | undefined)?.message;

function FieldError({ id, message }: { id: string; message: string | undefined }) {
  return message === undefined ? null : (
    <p id={id} role="alert" className="text-sm text-destructive">
      {message}
    </p>
  );
}

function FailClosedFields({ form, settings }: { form: SettingsForm; settings: SafetySettings }) {
  const base = useId();
  const values = useWatch({ control: form.control, name: "failClosed" });
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium">Fail closed when a check is unavailable</legend>
      <p className="text-xs text-muted-foreground">
        A check that fails closed blocks or holds content while its provider is unavailable. A
        relaxed check lets content through.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        {failClosedKeys.map((key) => {
          const locked = settings.lockedChecks.includes(failClosedCheck[key]);
          const id = `${base}-${key}`;
          return (
            <div key={key} className="flex items-start gap-3">
              <Switch
                id={id}
                checked={locked || values[key]}
                disabled={locked}
                aria-describedby={locked ? `${id}-locked` : undefined}
                onCheckedChange={(next) => {
                  form.setValue(`failClosed.${key}`, next, { shouldDirty: true });
                }}
              />
              <div className="space-y-0.5">
                <Label htmlFor={id}>{failClosedLabels[key]}</Label>
                {locked ? (
                  <p id={`${id}-locked`} className="text-xs text-muted-foreground">
                    Always fails closed in this environment.
                  </p>
                ) : null}
              </div>
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}

interface NumberFieldProps {
  form: SettingsForm;
  name: "injectionThresholdMilli" | "reviewHoldHours";
  label: string;
  hint: string;
  min: number;
  max: number;
}

function NumberField({ form, name, label, hint, min, max }: NumberFieldProps) {
  const id = useId();
  const message = errorOf(form, name);
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        step={1}
        className="font-mono"
        aria-invalid={message !== undefined}
        aria-describedby={`${id}-hint${message === undefined ? "" : ` ${id}-message`}`}
        {...form.register(name)}
      />
      <p id={`${id}-hint`} className="text-xs text-muted-foreground">
        {hint}
      </p>
      <FieldError id={`${id}-message`} message={message} />
    </div>
  );
}

function InjectionFields({ form }: { form: SettingsForm }) {
  const id = useId();
  return (
    <fieldset className="grid gap-4 sm:grid-cols-2">
      <legend className="mb-2 text-sm font-medium">Prompt-injection classifier</legend>
      <div className="space-y-2">
        <Label htmlFor={id}>Model</Label>
        <NativeSelect id={id} {...form.register("injectionModel")}>
          {INJECTION_MODELS.map((model) => (
            <option key={model} value={model}>
              {injectionModelLabels[model]}
            </option>
          ))}
        </NativeSelect>
      </div>
      <NumberField
        form={form}
        name="injectionThresholdMilli"
        label="Block at score (thousandths)"
        hint={`From ${String(INJECTION_THRESHOLD_MIN)} to ${String(MILLI_MAX)}. Scores from 500 up to this value go to the guard model or to review.`}
        min={INJECTION_THRESHOLD_MIN}
        max={MILLI_MAX}
      />
    </fieldset>
  );
}

function ThresholdFields({ form, categories }: { form: SettingsForm; categories: string[] }) {
  const base = useId();
  const { fields, append, remove } = useFieldArray({ control: form.control, name: "thresholds" });
  const rows = useWatch({ control: form.control, name: "thresholds" });
  const firstCategory = categories[0] ?? "";
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium">Moderation thresholds</legend>
      <p className="text-xs text-muted-foreground">
        Scores are thousandths. A score at or above the review value opens a review or refuses the
        content, depending on what it is; a score at or above the block value refuses it. Overrides
        replace the default for one kind of content.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[40rem] text-sm">
          <caption className="sr-only">Moderation thresholds by category</caption>
          <thead>
            <tr className="text-left text-muted-foreground">
              <th scope="col" className="py-2 pr-3 font-normal">
                Applies to
              </th>
              <th scope="col" className="py-2 pr-3 font-normal">
                Category
              </th>
              <th scope="col" className="py-2 pr-3 font-normal">
                Review at
              </th>
              <th scope="col" className="py-2 pr-3 font-normal">
                Block at
              </th>
              <th scope="col" className="py-2 font-normal">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {fields.map((field, index) => {
              const row = rows[index] ?? field;
              const isDefault = field.subject === DEFAULT_SUBJECT;
              const scope = isDefault ? "default" : subjectLabel(row.subject);
              const name = `${row.category} (${scope})`;
              const reviewError = errorOf(form, `thresholds.${String(index)}.review`);
              const blockError = errorOf(form, `thresholds.${String(index)}.block`);
              const subjectError = errorOf(form, `thresholds.${String(index)}.subject`);
              const categoryError = errorOf(form, `thresholds.${String(index)}.category`);
              const rowId = `${base}-${field.id}`;
              return (
                <tr key={field.id} className="border-t align-top">
                  <td className="py-2 pr-3">
                    {isDefault ? (
                      "Every kind of content"
                    ) : (
                      <>
                        <NativeSelect
                          aria-label={`Content for the ${row.category} override`}
                          aria-invalid={subjectError !== undefined}
                          {...form.register(`thresholds.${index}.subject`)}
                        >
                          {SUBJECT_TYPES.map((subject) => (
                            <option key={subject} value={subject}>
                              {subjectTypeLabels[subject]}
                            </option>
                          ))}
                        </NativeSelect>
                        <FieldError id={`${rowId}-subject`} message={subjectError} />
                      </>
                    )}
                  </td>
                  <td className="py-2 pr-3 font-mono">
                    {isDefault ? (
                      row.category
                    ) : (
                      <>
                        <NativeSelect
                          aria-label={`Category of the ${scope} override`}
                          aria-invalid={categoryError !== undefined}
                          {...form.register(`thresholds.${index}.category`)}
                        >
                          {categories.map((category) => (
                            <option key={category} value={category}>
                              {category}
                            </option>
                          ))}
                        </NativeSelect>
                        <FieldError id={`${rowId}-category`} message={categoryError} />
                      </>
                    )}
                  </td>
                  <td className="py-2 pr-3">
                    <Input
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={MILLI_MAX}
                      className="w-24 font-mono"
                      aria-label={`Review threshold for ${name}`}
                      aria-invalid={reviewError !== undefined}
                      aria-describedby={reviewError === undefined ? undefined : `${rowId}-review`}
                      {...form.register(`thresholds.${index}.review`)}
                    />
                    <FieldError id={`${rowId}-review`} message={reviewError} />
                  </td>
                  <td className="py-2 pr-3">
                    <Input
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={MILLI_MAX}
                      className="w-24 font-mono"
                      aria-label={`Block threshold for ${name}`}
                      aria-invalid={blockError !== undefined}
                      aria-describedby={blockError === undefined ? undefined : `${rowId}-block`}
                      {...form.register(`thresholds.${index}.block`)}
                    />
                    <FieldError id={`${rowId}-block`} message={blockError} />
                  </td>
                  <td className="py-2">
                    {isDefault ? null : (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        aria-label={`Remove the ${name} override`}
                        onClick={() => {
                          remove(index);
                        }}
                      >
                        <Trash2Icon aria-hidden="true" />
                      </Button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {firstCategory === "" ? null : (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            const fallback = rows.find(
              (row) => row.subject === DEFAULT_SUBJECT && row.category === firstCategory,
            );
            append({
              subject: FIRST_OVERRIDE_SUBJECT,
              category: firstCategory,
              review: fallback?.review ?? "0",
              block: fallback?.block ?? String(MILLI_MAX),
            });
          }}
        >
          <PlusIcon aria-hidden="true" /> Add an override
        </Button>
      )}
    </fieldset>
  );
}

function SettingsEditor({ settings }: { settings: SafetySettings }) {
  const update = useUpdateSafetySettings();
  const [failure, setFailure] = useState<string | null>(null);
  const [unchanged, setUnchanged] = useState(false);
  const form = useForm<SettingsFormValues>({
    resolver: zodResolver(settingsFormSchema),
    defaultValues: settingsFormValues(settings),
  });
  const categories = Object.keys(settings.thresholds.defaults).toSorted();
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    const changes = toSettingsUpdate(values, settings);
    setUnchanged(changes === null);
    if (changes === null) {
      return;
    }
    try {
      const saved = await update.mutateAsync(changes);
      form.reset(settingsFormValues(saved));
      toast.success("Safety settings saved");
    } catch (error) {
      setFailure(adminSafetyErrorMessage(error));
    }
  });
  return (
    <Form {...form}>
      <form
        noValidate
        aria-label="Safety settings"
        className="space-y-8"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <FailClosedFields form={form} settings={settings} />
        <InjectionFields form={form} />
        <div className="max-w-sm">
          <NumberField
            form={form}
            name="reviewHoldHours"
            label="Hours a held video waits for review"
            hint={`From ${String(REVIEW_HOLD_HOURS_MIN)} to ${String(REVIEW_HOLD_HOURS_MAX)} hours. After that the video stops and its credits are returned.`}
            min={REVIEW_HOLD_HOURS_MIN}
            max={REVIEW_HOLD_HOURS_MAX}
          />
        </div>
        <ThresholdFields form={form} categories={categories} />
        {unchanged ? (
          <p role="alert" className="text-sm text-destructive">
            Nothing changed. Edit a value before saving.
          </p>
        ) : null}
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        <Button type="submit" disabled={update.isPending} aria-busy={update.isPending}>
          {update.isPending ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : null}
          Save settings
        </Button>
      </form>
    </Form>
  );
}

const versionKey = (settings: SafetySettings): string => JSON.stringify(settings.versions);

export function SafetySettingsPanel() {
  const settings = useSafetySettings();
  if (settings.isPending) {
    return <Skeleton role="status" aria-label="Loading the safety settings" className="h-96" />;
  }
  if (settings.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminSafetyErrorMessage(settings.error)}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void settings.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  const data = settings.data;
  return (
    <div className="space-y-6">
      <DetailSection title="Providers">
        <DetailList
          items={[
            {
              label: "Moderation",
              value: (
                <span className="font-mono">{`${data.providers.moderation} (${data.providers.moderationModel})`}</span>
              ),
            },
            {
              label: "Child safety",
              value: data.providers.childSafetyConfigured ? (
                <span className="font-mono">{data.providers.childSafety}</span>
              ) : (
                "Not configured. Image uploads are refused in production."
              ),
            },
          ]}
        />
      </DetailSection>
      <DetailSection title="Checks">
        <SettingsEditor key={versionKey(data)} settings={data} />
      </DetailSection>
    </div>
  );
}
