"use client";

import { useFormContext, useWatch } from "react-hook-form";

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
  editableSkillLayers,
  layerHints,
  layerLabels,
  parseLayer,
  SKILL_DESCRIPTION_MAX,
  type SkillFormValues,
} from "@/features/skills/schemas/skills.schema";

interface SkillFrontmatterFieldsProps {
  nameLocked: boolean;
}

export function SkillFrontmatterFields({ nameLocked }: SkillFrontmatterFieldsProps) {
  const form = useFormContext<SkillFormValues>();
  const layer = useWatch({ control: form.control, name: "layer" });
  const description = useWatch({ control: form.control, name: "description" });
  return (
    <fieldset className="grid gap-5 md:grid-cols-2">
      <legend className="mb-3 text-sm font-medium">Frontmatter</legend>
      <FormField
        control={form.control}
        name="name"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Name</FormLabel>
            <FormControl>
              <Input
                autoComplete="off"
                spellCheck={false}
                className="font-mono"
                {...field}
                disabled={nameLocked}
              />
            </FormControl>
            <FormDescription>
              {nameLocked
                ? "The name is the skill's identifier and cannot change."
                : "Lowercase letters, digits and single hyphens. It cannot change later."}
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="layer"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Layer</FormLabel>
            <FormControl>
              <NativeSelect
                name={field.name}
                ref={field.ref}
                value={field.value}
                onBlur={field.onBlur}
                onChange={(event) => {
                  field.onChange(parseLayer(event.target.value) ?? field.value);
                }}
              >
                {editableSkillLayers.map((option) => (
                  <option key={option} value={option}>
                    {layerLabels[option]}
                  </option>
                ))}
              </NativeSelect>
            </FormControl>
            <FormDescription>{layerHints[layer]}</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="description"
        render={({ field }) => (
          <FormItem className="md:col-span-2">
            <FormLabel>Description</FormLabel>
            <FormControl>
              <Textarea rows={3} {...field} />
            </FormControl>
            <FormDescription className="font-mono">
              {`${String(description.length)} / ${String(SKILL_DESCRIPTION_MAX)} characters. The router reads this to decide when to use the skill.`}
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="license"
        render={({ field }) => (
          <FormItem>
            <FormLabel>License (optional)</FormLabel>
            <FormControl>
              <Input autoComplete="off" {...field} />
            </FormControl>
            <FormDescription>For example MIT. Included when you export the skill.</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      {layer === "style" ? (
        <FormField
          control={form.control}
          name="tokens"
          render={({ field }) => (
            <FormItem className="md:col-span-2">
              <FormLabel>Colour tokens</FormLabel>
              <FormControl>
                <Textarea rows={4} spellCheck={false} className="font-mono" {...field} />
              </FormControl>
              <FormDescription>
                Declarations such as --mo-bg followed by a colon and an opaque colour. Only the
                known token names and colours with enough contrast are accepted.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
      ) : null}
    </fieldset>
  );
}
