"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, PencilIcon } from "lucide-react";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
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
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  adminPublishingErrorMessage,
  isSpecVersionConflict,
  NOTHING_CHANGED_MESSAGE,
} from "@/features/admin-publishing/errors";
import { useUpdatePlatformSpec } from "@/features/admin-publishing/hooks/use-admin-publishing";
import {
  buildSpecUpdate,
  clearableLabels,
  isClearable,
  MAX_API_VERSION_CHARS,
  sourceUrlsOf,
  specFormSchema,
  type SpecFormValues,
  specFormValues,
  specNumberFields,
  specNumberNames,
} from "@/features/admin-publishing/schemas/admin-publishing.schema";
import type { PlatformSpec } from "@/features/admin-publishing/types/admin-publishing.types";
import { safeHref } from "@/features/generation/schemas/job-context.schema";
import { platformName } from "@/features/publishing/platforms";

interface SpecFormProps {
  spec: PlatformSpec;
  onSaved: () => void;
  onConflict: () => void;
}

interface RemoveLimitProps {
  name: keyof typeof clearableLabels;
  checked: boolean;
  onChange: (next: boolean) => void;
}

function RemoveLimit({ name, checked, onChange }: RemoveLimitProps) {
  const id = useId();
  return (
    <div className="flex items-center gap-2">
      <Checkbox
        id={id}
        checked={checked}
        onCheckedChange={(next) => {
          onChange(next === true);
        }}
      />
      <Label htmlFor={id} className="text-sm font-normal">
        {`Remove ${clearableLabels[name]}`}
      </Label>
    </div>
  );
}

function SpecForm({ spec, onSaved, onConflict }: SpecFormProps) {
  const update = useUpdatePlatformSpec();
  const [failure, setFailure] = useState<unknown>(null);
  const [unchanged, setUnchanged] = useState(false);
  const form = useForm<SpecFormValues>({
    resolver: zodResolver(specFormSchema),
    defaultValues: specFormValues(spec),
  });
  const sources = sourceUrlsOf(spec);
  const initial = specFormValues(spec);
  const cleared = useWatch({ control: form.control, name: "clear" });

  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    const body = buildSpecUpdate(spec, values);
    setUnchanged(body === null);
    if (body === null) {
      return;
    }
    try {
      await update.mutateAsync({ platform: spec.platform, update: body });
      onSaved();
    } catch (error) {
      if (isSpecVersionConflict(error)) {
        onConflict();
        return;
      }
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
          name="isEnabled"
          render={({ field }) => (
            <FormItem className="flex items-center justify-between gap-4 rounded-lg border p-3">
              <div className="space-y-1">
                <FormLabel>Enabled</FormLabel>
                <FormDescription>
                  When off, nobody can publish to this platform, whatever the feature flags say.
                </FormDescription>
              </div>
              <FormControl>
                <Switch checked={field.value} onCheckedChange={field.onChange} />
              </FormControl>
            </FormItem>
          )}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          {specNumberNames.map((name) => {
            const removable = isClearable(name) && initial[name] !== "";
            const removed = isClearable(name) && cleared[name];
            return (
              <FormField
                key={name}
                control={form.control}
                name={name}
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>{specNumberFields[name].label}</FormLabel>
                    <FormControl>
                      <Input inputMode="decimal" autoComplete="off" disabled={removed} {...field} />
                    </FormControl>
                    <FormDescription>
                      {removed
                        ? "This limit is removed when you save."
                        : specNumberFields[name].hint}
                    </FormDescription>
                    {removable ? (
                      <RemoveLimit
                        name={name}
                        checked={removed}
                        onChange={(next) => {
                          form.setValue(`clear.${name}`, next, { shouldDirty: true });
                          form.setValue(name, next ? "" : initial[name]);
                          form.clearErrors(name);
                        }}
                      />
                    ) : null}
                    <FormMessage />
                  </FormItem>
                )}
              />
            );
          })}
          <FormField
            control={form.control}
            name="apiVersion"
            render={({ field }) => (
              <FormItem>
                <FormLabel>API version</FormLabel>
                <FormControl>
                  <Input
                    autoComplete="off"
                    maxLength={MAX_API_VERSION_CHARS}
                    disabled={cleared.apiVersion}
                    {...field}
                  />
                </FormControl>
                <FormDescription>
                  {cleared.apiVersion
                    ? "The API version is removed when you save."
                    : "The platform API version Motionile sends."}
                </FormDescription>
                {initial.apiVersion === "" ? null : (
                  <RemoveLimit
                    name="apiVersion"
                    checked={cleared.apiVersion}
                    onChange={(next) => {
                      form.setValue("clear.apiVersion", next, { shouldDirty: true });
                      form.setValue("apiVersion", next ? "" : initial.apiVersion);
                    }}
                  />
                )}
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="verifiedOn"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Verified on</FormLabel>
                <FormControl>
                  <Input type="date" {...field} />
                </FormControl>
                <FormDescription>
                  The day you checked these values against the official documentation.
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
        </div>
        {sources.length > 0 ? (
          <section aria-label="Official sources" className="space-y-1 text-sm">
            <h3 className="font-medium">Official sources</h3>
            <ul className="space-y-1">
              {sources.map((source) => {
                const href = safeHref(source);
                return (
                  <li key={source} className="break-all">
                    {href === null ? (
                      source
                    ) : (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
                      >
                        {source}
                      </a>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}
        {unchanged ? (
          <p role="alert" className="text-sm text-destructive">
            {NOTHING_CHANGED_MESSAGE}
          </p>
        ) : null}
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {adminPublishingErrorMessage(failure)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={update.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={update.isPending} aria-busy={update.isPending}>
            {update.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Save changes
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

interface SpecEditDialogProps {
  spec: PlatformSpec;
  onSaved: () => void;
  onConflict: () => void;
}

export function SpecEditDialog({ spec, onSaved, onConflict }: SpecEditDialogProps) {
  const [open, setOpen] = useState(false);
  const name = platformName(spec.platform);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" variant="outline" size="sm" aria-label={`Edit ${name}`}>
          <PencilIcon aria-hidden="true" /> Edit
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{`Edit the ${name} specification`}</DialogTitle>
          <DialogDescription>
            These limits decide what Motionile accepts for this platform. Take them only from the
            platform&apos;s official documentation, and record the day you verified them.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <SpecForm
            spec={spec}
            onSaved={() => {
              setOpen(false);
              onSaved();
            }}
            onConflict={() => {
              setOpen(false);
              onConflict();
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
