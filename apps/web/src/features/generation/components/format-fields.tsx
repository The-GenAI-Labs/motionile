"use client";

import { PlusIcon, Trash2Icon } from "lucide-react";
import type { ReactNode } from "react";
import { type FieldErrors, useFieldArray, type UseFormReturn, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  MAX_KEY_FEATURES,
  MAX_QUOTES,
  MAX_TABLE_COLUMNS,
  MAX_TABLE_ROWS,
  MIN_TABLE_COLUMNS,
} from "@/features/generation/schemas/format-fields.schema";
import type { CreateJobFormValues } from "@/features/generation/schemas/generation.schema";
import type { FieldsKind } from "@/features/generation/types/generation.types";

type CreateForm = UseFormReturn<CreateJobFormValues>;

const collectMessages = (value: unknown, found: Set<string>): void => {
  if (value === null || typeof value !== "object") {
    return;
  }
  const record = value as Record<string, unknown>;
  if (typeof record["message"] === "string" && record["message"] !== "") {
    found.add(record["message"]);
  }
  for (const [key, nested] of Object.entries(record)) {
    if (key !== "ref" && key !== "message" && key !== "type") {
      collectMessages(nested, found);
    }
  }
};

export const formatFieldMessages = (errors: FieldErrors<CreateJobFormValues>): string[] => {
  const found = new Set<string>();
  collectMessages(errors.formatFields, found);
  return [...found];
};

interface TextFieldProps {
  id: string;
  label: string;
  hint?: string;
  error: string | undefined;
  children: ReactNode;
}

function FieldShell({ id, label, hint, error, children }: TextFieldProps) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint === undefined ? null : <p className="text-xs text-muted-foreground">{hint}</p>}
      {error === undefined ? null : (
        <p id={`${id}-error`} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

function ProductFields({ form }: { form: CreateForm }) {
  const { register, formState } = form;
  const errors = formState.errors.formatFields?.product;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <FieldShell
        id="format-product-name"
        label="Product name"
        error={errors?.productName?.message}
      >
        <Input
          id="format-product-name"
          aria-invalid={errors?.productName !== undefined}
          {...register("formatFields.product.productName")}
        />
      </FieldShell>
      <FieldShell
        id="format-product-cta"
        label="Call to action"
        hint="The exact words the video ends with, for example Start your free trial."
        error={errors?.ctaText?.message}
      >
        <Input
          id="format-product-cta"
          aria-invalid={errors?.ctaText !== undefined}
          {...register("formatFields.product.ctaText")}
        />
      </FieldShell>
      <FieldShell
        id="format-product-offer"
        label="Offer (optional)"
        hint="Used word for word. Leave empty if there is no offer."
        error={errors?.offer?.message}
      >
        <Input
          id="format-product-offer"
          aria-invalid={errors?.offer !== undefined}
          {...register("formatFields.product.offer")}
        />
      </FieldShell>
      <FieldShell
        id="format-product-url"
        label="Web address (optional)"
        error={errors?.url?.message}
      >
        <Input
          id="format-product-url"
          type="url"
          inputMode="url"
          placeholder="https://"
          aria-invalid={errors?.url !== undefined}
          {...register("formatFields.product.url")}
        />
      </FieldShell>
      <div className="sm:col-span-2">
        <FieldShell
          id="format-product-features"
          label={`Key features (one per line, up to ${String(MAX_KEY_FEATURES)})`}
          hint="The video mentions only the features you list here."
          error={errors?.keyFeatures?.message}
        >
          <Textarea
            id="format-product-features"
            rows={4}
            aria-invalid={errors?.keyFeatures !== undefined}
            {...register("formatFields.product.keyFeatures")}
          />
        </FieldShell>
      </div>
    </div>
  );
}

function EventFields({ form }: { form: CreateForm }) {
  const { register, formState } = form;
  const errors = formState.errors.formatFields?.event;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div className="sm:col-span-2">
        <FieldShell id="format-event-title" label="Event title" error={errors?.title?.message}>
          <Input
            id="format-event-title"
            aria-invalid={errors?.title !== undefined}
            {...register("formatFields.event.title")}
          />
        </FieldShell>
      </div>
      <FieldShell id="format-event-date" label="Date" error={errors?.date?.message}>
        <Input
          id="format-event-date"
          type="date"
          aria-invalid={errors?.date !== undefined}
          {...register("formatFields.event.date")}
        />
      </FieldShell>
      <FieldShell
        id="format-event-time"
        label="Start time (optional)"
        error={errors?.startTime?.message}
      >
        <Input
          id="format-event-time"
          type="time"
          aria-invalid={errors?.startTime !== undefined}
          {...register("formatFields.event.startTime")}
        />
      </FieldShell>
      <FieldShell
        id="format-event-zone"
        label="Time zone"
        hint="For example Asia/Kolkata. The video shows it beside the time."
        error={errors?.timezone?.message}
      >
        <Input
          id="format-event-zone"
          aria-invalid={errors?.timezone !== undefined}
          {...register("formatFields.event.timezone")}
        />
      </FieldShell>
      <FieldShell
        id="format-event-place"
        label="Place or joining link"
        error={errors?.place?.message}
      >
        <Input
          id="format-event-place"
          aria-invalid={errors?.place !== undefined}
          {...register("formatFields.event.place")}
        />
      </FieldShell>
      <div className="sm:col-span-2">
        <FieldShell
          id="format-event-cta"
          label="Call to action (optional)"
          hint="For example Register at the link below."
          error={errors?.ctaText?.message}
        >
          <Input
            id="format-event-cta"
            aria-invalid={errors?.ctaText !== undefined}
            {...register("formatFields.event.ctaText")}
          />
        </FieldShell>
      </div>
    </div>
  );
}

function DataTableFields({ form }: { form: CreateForm }) {
  const { control, register, setValue, getValues, formState } = form;
  const table = useWatch({ control, name: "formatFields.dataTable" });
  const errors = formState.errors.formatFields?.dataTable;
  const replace = (next: CreateJobFormValues["formatFields"]["dataTable"]) => {
    setValue("formatFields.dataTable", next, {
      shouldDirty: true,
      shouldValidate: formState.isSubmitted,
    });
  };
  const addColumn = () => {
    const current = getValues("formatFields.dataTable");
    replace({
      ...current,
      columns: [...current.columns, { value: "" }],
      rows: current.rows.map((row) => ({ cells: [...row.cells, { value: "" }] })),
    });
  };
  const removeColumn = (index: number) => {
    const current = getValues("formatFields.dataTable");
    replace({
      ...current,
      columns: current.columns.filter((_, position) => position !== index),
      rows: current.rows.map((row) => ({
        cells: row.cells.filter((_, position) => position !== index),
      })),
    });
  };
  const addRow = () => {
    const current = getValues("formatFields.dataTable");
    replace({
      ...current,
      rows: [...current.rows, { cells: current.columns.map(() => ({ value: "" })) }],
    });
  };
  const removeRow = (index: number) => {
    const current = getValues("formatFields.dataTable");
    replace({ ...current, rows: current.rows.filter((_, position) => position !== index) });
  };
  const columnName = (index: number): string => {
    const name = table.columns[index]?.value.trim() ?? "";
    return name === "" ? `Column ${String(index + 1)}` : name;
  };
  return (
    <div className="space-y-4">
      <fieldset className="space-y-2">
        <legend className="text-sm text-subtle-foreground">
          {`Columns, ${String(MIN_TABLE_COLUMNS)} to ${String(MAX_TABLE_COLUMNS)}`}
        </legend>
        <ul className="grid gap-2 sm:grid-cols-2">
          {table.columns.map((_, index) => (
            <li key={`column-${String(index)}`} className="flex items-end gap-2">
              <div className="flex-1 space-y-1">
                <Label htmlFor={`format-column-${String(index)}`}>
                  {`Column ${String(index + 1)} name`}
                </Label>
                <Input
                  id={`format-column-${String(index)}`}
                  aria-invalid={errors?.columns?.[index]?.value !== undefined}
                  {...register(`formatFields.dataTable.columns.${index}.value`)}
                />
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove column ${String(index + 1)}`}
                disabled={table.columns.length <= MIN_TABLE_COLUMNS}
                onClick={() => {
                  removeColumn(index);
                }}
              >
                <Trash2Icon aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={table.columns.length >= MAX_TABLE_COLUMNS}
          onClick={addColumn}
        >
          <PlusIcon aria-hidden="true" /> Add column
        </Button>
      </fieldset>
      <fieldset className="space-y-2">
        <legend className="text-sm text-subtle-foreground">
          {`Rows, up to ${String(MAX_TABLE_ROWS)}`}
        </legend>
        <ol className="space-y-3">
          {table.rows.map((row, rowIndex) => (
            <li
              key={`row-${String(rowIndex)}`}
              aria-label={`Row ${String(rowIndex + 1)}`}
              className="space-y-2 rounded-lg border p-3"
            >
              <div className="grid gap-2 sm:grid-cols-3">
                {row.cells.map((_, cellIndex) => {
                  const id = `format-cell-${String(rowIndex)}-${String(cellIndex)}`;
                  return (
                    <div key={id} className="space-y-1">
                      <Label htmlFor={id}>
                        {`Row ${String(rowIndex + 1)}, ${columnName(cellIndex)}`}
                      </Label>
                      <Input
                        id={id}
                        aria-invalid={
                          errors?.rows?.[rowIndex]?.cells?.[cellIndex]?.value !== undefined
                        }
                        {...register(
                          `formatFields.dataTable.rows.${rowIndex}.cells.${cellIndex}.value`,
                        )}
                      />
                    </div>
                  );
                })}
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={table.rows.length <= 1}
                onClick={() => {
                  removeRow(rowIndex);
                }}
              >
                <Trash2Icon aria-hidden="true" /> {`Remove row ${String(rowIndex + 1)}`}
              </Button>
            </li>
          ))}
        </ol>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={table.rows.length >= MAX_TABLE_ROWS}
          onClick={addRow}
        >
          <PlusIcon aria-hidden="true" /> Add row
        </Button>
      </fieldset>
      <FieldShell
        id="format-source-note"
        label="Where the figures come from"
        hint="For example Company survey, March 2026. The video cites it."
        error={errors?.sourceNote?.message}
      >
        <Input
          id="format-source-note"
          aria-invalid={errors?.sourceNote !== undefined}
          {...register("formatFields.dataTable.sourceNote")}
        />
      </FieldShell>
    </div>
  );
}

function QuoteFields({ form }: { form: CreateForm }) {
  const { control, register, formState } = form;
  const { fields, append, remove } = useFieldArray({ control, name: "formatFields.quotes.items" });
  const errors = formState.errors.formatFields?.quotes?.items;
  return (
    <div className="space-y-3">
      <ol className="space-y-3">
        {fields.map((field, index) => {
          const number = String(index + 1);
          const itemErrors = errors?.[index];
          return (
            <li
              key={field.id}
              aria-label={`Quotation ${number}`}
              className="space-y-3 rounded-lg border p-3"
            >
              <FieldShell
                id={`format-quote-${number}`}
                label={`Quotation ${number}`}
                hint="Shown word for word."
                error={itemErrors?.text?.message}
              >
                <Textarea
                  id={`format-quote-${number}`}
                  rows={2}
                  aria-invalid={itemErrors?.text !== undefined}
                  {...register(`formatFields.quotes.items.${index}.text`)}
                />
              </FieldShell>
              <div className="grid gap-3 sm:grid-cols-2">
                <FieldShell
                  id={`format-speaker-${number}`}
                  label={`Quotation ${number} speaker`}
                  error={itemErrors?.speaker?.message}
                >
                  <Input
                    id={`format-speaker-${number}`}
                    aria-invalid={itemErrors?.speaker !== undefined}
                    {...register(`formatFields.quotes.items.${index}.speaker`)}
                  />
                </FieldShell>
                <FieldShell
                  id={`format-role-${number}`}
                  label={`Quotation ${number} role (optional)`}
                  error={itemErrors?.role?.message}
                >
                  <Input
                    id={`format-role-${number}`}
                    aria-invalid={itemErrors?.role !== undefined}
                    {...register(`formatFields.quotes.items.${index}.role`)}
                  />
                </FieldShell>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={fields.length <= 1}
                onClick={() => {
                  remove(index);
                }}
              >
                <Trash2Icon aria-hidden="true" /> {`Remove quotation ${number}`}
              </Button>
            </li>
          );
        })}
      </ol>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={fields.length >= MAX_QUOTES}
        onClick={() => {
          append({ text: "", speaker: "", role: "" });
        }}
      >
        <PlusIcon aria-hidden="true" /> Add quotation
      </Button>
    </div>
  );
}

const sectionText = {
  product: {
    title: "Product details",
    description:
      "The video states only what you enter here and in your sources. Nothing is made up.",
  },
  event: {
    title: "Event details",
    description: "The date, time, time zone and place are shown exactly as you enter them.",
  },
  data_table: {
    title: "Data table",
    description: "Every figure in the video comes from this table or a cited source.",
  },
  quotes: {
    title: "Quotations",
    description: "Each quotation is shown word for word with the speaker you name.",
  },
} as const satisfies Record<Exclude<FieldsKind, "none">, { title: string; description: string }>;

interface FormatFieldsProps {
  form: CreateForm;
  kind: FieldsKind;
  serverMessages: readonly string[];
}

export function FormatFields({ form, kind, serverMessages }: FormatFieldsProps) {
  if (kind === "none") {
    return null;
  }
  const text = sectionText[kind];
  const messages = [...new Set([...formatFieldMessages(form.formState.errors), ...serverMessages])];
  return (
    <section aria-labelledby="format-fields-heading" className="space-y-4 rounded-xl border p-4">
      <div className="space-y-1">
        <h2 id="format-fields-heading" className="text-sm font-medium">
          {text.title}
        </h2>
        <p className="text-xs text-muted-foreground">{text.description}</p>
      </div>
      {kind === "product" ? <ProductFields form={form} /> : null}
      {kind === "event" ? <EventFields form={form} /> : null}
      {kind === "data_table" ? <DataTableFields form={form} /> : null}
      {kind === "quotes" ? <QuoteFields form={form} /> : null}
      {messages.length > 0 ? (
        <ul aria-label={`Problems with the ${text.title.toLowerCase()}`} className="space-y-1">
          {messages.map((message) => (
            <li key={message} role="alert" className="text-sm text-destructive">
              {message}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
