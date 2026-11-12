"use client";

import { type UseFormReturn, useWatch } from "react-hook-form";

import { Checkbox } from "@/components/ui/checkbox";
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import {
  type AssetFormValues,
  PREVIEW_ACCEPT,
  RUNTIME_ASSET_KINDS,
  runtimeAssetKindAccept,
  runtimeAssetKindHints,
  runtimeAssetKindLabels,
} from "@/features/admin-runtime-assets/schemas/admin-runtime-assets.schema";

interface RuntimeAssetFormFieldsProps {
  form: UseFormReturn<AssetFormValues>;
  mode: "upload" | "edit";
}

function UploadOnlyFields({ form }: { form: UseFormReturn<AssetFormValues> }) {
  const kind = useWatch({ control: form.control, name: "kind" });
  return (
    <>
      <FormField
        control={form.control}
        name="kind"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Kind</FormLabel>
            <FormControl>
              <NativeSelect {...field}>
                {RUNTIME_ASSET_KINDS.map((value) => (
                  <option key={value} value={value}>
                    {runtimeAssetKindLabels[value]}
                  </option>
                ))}
              </NativeSelect>
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="slug"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Slug</FormLabel>
            <FormControl>
              <Input autoComplete="off" className="font-mono" {...field} />
            </FormControl>
            <FormDescription>The asset ID scenes use. It cannot be changed later.</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="file"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <FormLabel>File</FormLabel>
            <FormControl>
              <Input
                type="file"
                accept={runtimeAssetKindAccept[kind]}
                name={field.name}
                ref={field.ref}
                onBlur={field.onBlur}
                onChange={(event) => {
                  field.onChange(event.target.files?.[0]);
                }}
              />
            </FormControl>
            <FormDescription>{runtimeAssetKindHints[kind]}</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="preview"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <FormLabel>Preview image (optional)</FormLabel>
            <FormControl>
              <Input
                type="file"
                accept={PREVIEW_ACCEPT}
                name={field.name}
                ref={field.ref}
                onBlur={field.onBlur}
                onChange={(event) => {
                  field.onChange(event.target.files?.[0]);
                }}
              />
            </FormControl>
            <FormDescription>
              PNG, JPEG or WebP up to 2 MB. Textures and environment maps get a preview made from
              the image itself.
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
    </>
  );
}

export function RuntimeAssetFormFields({ form, mode }: RuntimeAssetFormFieldsProps) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {mode === "upload" ? <UploadOnlyFields form={form} /> : null}
      <FormField
        control={form.control}
        name="title"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Title</FormLabel>
            <FormControl>
              <Input autoComplete="off" {...field} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="tags"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Tags</FormLabel>
            <FormControl>
              <Input autoComplete="off" className="font-mono" {...field} />
            </FormControl>
            <FormDescription>Comma separated, for example icon, success.</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="description"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <FormLabel>Description</FormLabel>
            <FormControl>
              <Textarea rows={3} {...field} />
            </FormControl>
            <FormDescription>
              Scene generation reads this to decide when the asset fits, so describe what it shows.
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="licence"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Licence</FormLabel>
            <FormControl>
              <Input autoComplete="off" {...field} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="author"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Author</FormLabel>
            <FormControl>
              <Input autoComplete="off" {...field} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="licenceUrl"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <FormLabel>Licence URL</FormLabel>
            <FormControl>
              <Input type="url" inputMode="url" autoComplete="off" {...field} />
            </FormControl>
            <FormDescription>An https link to the licence terms.</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="sourceUrl"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <FormLabel>Source URL</FormLabel>
            <FormControl>
              <Input type="url" inputMode="url" autoComplete="off" {...field} />
            </FormControl>
            <FormDescription>An https link to the page the asset came from.</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="attributionRequired"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <div className="flex items-start gap-3">
              <FormControl>
                <Checkbox
                  checked={field.value}
                  onCheckedChange={(checked) => {
                    field.onChange(checked === true);
                  }}
                />
              </FormControl>
              <div className="grid gap-1">
                <FormLabel>The licence requires attribution</FormLabel>
                <FormDescription>
                  Rendered videos carry no credits, so an asset that requires attribution cannot be
                  enabled.
                </FormDescription>
              </div>
            </div>
          </FormItem>
        )}
      />
    </div>
  );
}
