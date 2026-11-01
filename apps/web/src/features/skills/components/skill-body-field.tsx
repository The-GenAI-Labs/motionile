"use client";

import { useFormContext } from "react-hook-form";

import { FormDescription, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { LazyMarkdownEditor } from "@/features/skills/components/lazy-markdown-editor";
import { LazyMarkdownPreview } from "@/features/skills/components/lazy-markdown-preview";
import { bodyLengthLabel, type SkillFormValues } from "@/features/skills/schemas/skills.schema";

const LABEL_ID = "skill-body-label";

export function SkillBodyField() {
  const form = useFormContext<SkillFormValues>();
  return (
    <FormField
      control={form.control}
      name="body"
      render={({ field, fieldState }) => (
        <FormItem>
          <FormLabel id={LABEL_ID}>Instructions</FormLabel>
          <Tabs defaultValue="write" className="gap-3">
            <TabsList aria-label="Instructions view">
              <TabsTrigger value="write">Write</TabsTrigger>
              <TabsTrigger value="preview">Preview</TabsTrigger>
            </TabsList>
            <TabsContent value="write">
              <LazyMarkdownEditor
                id="skill-body"
                labelledBy={LABEL_ID}
                describedBy={
                  fieldState.error === undefined
                    ? "skill-body-description"
                    : "skill-body-description skill-body-message"
                }
                invalid={fieldState.error !== undefined}
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
              />
            </TabsContent>
            <TabsContent value="preview">
              <LazyMarkdownPreview source={field.value} label="Rendered instructions" />
            </TabsContent>
          </Tabs>
          <FormDescription id="skill-body-description" className="font-mono">
            {bodyLengthLabel(field.value.length)}
          </FormDescription>
          <FormMessage id="skill-body-message" />
        </FormItem>
      )}
    />
  );
}
