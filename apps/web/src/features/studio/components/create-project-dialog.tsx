"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";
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
import { NativeSelect } from "@/components/ui/native-select";
import { studioErrorMessage } from "@/features/studio/errors";
import { useCreateProject } from "@/features/studio/hooks/use-studio-projects";
import {
  ASPECT_OPTIONS,
  aspectLabels,
  createProjectFormSchema,
  type CreateProjectFormValues,
  FPS_OPTIONS,
  fpsFromForm,
} from "@/features/studio/schemas/studio.schema";

export type StartIntent = "import" | "upload";

interface CreateProjectDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  intent: StartIntent | null;
}

const DEFAULT_VALUES: CreateProjectFormValues = { name: "", aspect: "16:9", fps: "30" };

const intentDescriptions = {
  import: "Name the project, then pick one of your finished Motionile videos to start from.",
  upload: "Name the project, then choose the footage to upload.",
} as const satisfies Record<StartIntent, string>;

export function CreateProjectDialog({ open, onOpenChange, intent }: CreateProjectDialogProps) {
  const router = useRouter();
  const create = useCreateProject();
  const [failure, setFailure] = useState<string | null>(null);
  const form = useForm<CreateProjectFormValues>({
    resolver: zodResolver(createProjectFormSchema),
    defaultValues: DEFAULT_VALUES,
  });

  const close = (next: boolean) => {
    if (create.isPending) {
      return;
    }
    if (!next) {
      form.reset(DEFAULT_VALUES);
      setFailure(null);
    }
    onOpenChange(next);
  };

  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      const project = await create.mutateAsync({
        name: values.name.trim(),
        aspect: values.aspect,
        fps: fpsFromForm(values.fps),
      });
      const query = intent === null ? "" : `?start=${intent}`;
      router.push(`/studio/${project.id}${query}`);
    } catch (error) {
      setFailure(studioErrorMessage(error));
    }
  });

  let action: ReactNode = "Create project";
  if (create.isPending) {
    action = (
      <>
        <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        Creating
      </>
    );
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New Studio project</DialogTitle>
          <DialogDescription>
            {intent === null
              ? "Choose a name, a shape and a frame rate. You can change all of them later."
              : intentDescriptions[intent]}
          </DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form
            noValidate
            aria-label="New Studio project"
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
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField
                control={form.control}
                name="aspect"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Shape</FormLabel>
                    <FormControl>
                      <NativeSelect {...field}>
                        {ASPECT_OPTIONS.map((aspect) => (
                          <option key={aspect} value={aspect}>
                            {aspectLabels[aspect]}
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
                name="fps"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Frame rate</FormLabel>
                    <FormControl>
                      <NativeSelect {...field}>
                        {FPS_OPTIONS.map((fps) => (
                          <option key={fps} value={fps.toString()}>
                            {`${fps.toString()} frames per second`}
                          </option>
                        ))}
                      </NativeSelect>
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>
            {failure === null ? null : (
              <p role="alert" className="text-sm text-destructive">
                {failure}
              </p>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={create.isPending}
                onClick={() => {
                  close(false);
                }}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={create.isPending} aria-busy={create.isPending}>
                {action}
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
