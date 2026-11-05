"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { KeyRoundIcon, Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { SecretReveal } from "@/components/shared/secret-reveal";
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
import { integrationsErrorMessage } from "@/features/integrations/errors";
import {
  useCreateApiKey,
  useDailyLimitBounds,
} from "@/features/integrations/hooks/use-integrations";
import {
  API_KEY_NAME_MAX,
  apiKeyFormSchema,
  type ApiKeyFormValues,
  buildApiKeyRequest,
  expiryBounds,
} from "@/features/integrations/schemas/integrations.schema";
import { SCOPE_NAMES, scopeDescriptions } from "@/features/integrations/scopes";
import type { CreatedApiKey, Scope } from "@/features/integrations/types/integrations.types";

const DEFAULT_KEY_SCOPES: Scope[] = ["catalog:read", "videos:read", "credits:read"];

function CreateApiKeyForm({ onCreated }: { onCreated: (created: CreatedApiKey) => void }) {
  const create = useCreateApiKey();
  const { maximum } = useDailyLimitBounds();
  const [failure, setFailure] = useState<unknown>(null);
  const [bounds] = useState(() => expiryBounds(new Date()));
  const form = useForm<ApiKeyFormValues>({
    resolver: zodResolver(apiKeyFormSchema(maximum)),
    defaultValues: { name: "", scopes: DEFAULT_KEY_SCOPES, expiresOn: "", dailyCreditLimit: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      onCreated(await create.mutateAsync(buildApiKeyRequest(values)));
    } catch (error) {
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
          name="name"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Name</FormLabel>
              <FormControl>
                <Input maxLength={API_KEY_NAME_MAX} autoComplete="off" {...field} />
              </FormControl>
              <FormDescription>
                Helps you recognise the key later, for example the script that uses it.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="scopes"
          render={({ field, fieldState }) => (
            <fieldset
              className="space-y-2"
              aria-describedby={fieldState.error ? "api-key-scopes-error" : undefined}
            >
              <legend className="text-sm font-medium">Permissions</legend>
              <ul className="grid gap-2 sm:grid-cols-2">
                {SCOPE_NAMES.map((scope) => {
                  const description = scopeDescriptions[scope];
                  const id = `api-key-scope-${scope.replace(":", "-")}`;
                  return (
                    <li key={scope} className="flex gap-2 rounded-md border p-2">
                      <Checkbox
                        id={id}
                        checked={field.value.includes(scope)}
                        onCheckedChange={(checked) => {
                          field.onChange(
                            checked === true
                              ? [...field.value, scope]
                              : field.value.filter((value) => value !== scope),
                          );
                        }}
                        aria-describedby={`${id}-description`}
                      />
                      <div className="space-y-0.5">
                        <Label htmlFor={id}>{description.label}</Label>
                        <p id={`${id}-description`} className="text-xs text-muted-foreground">
                          {description.allows}
                        </p>
                      </div>
                    </li>
                  );
                })}
              </ul>
              {fieldState.error ? (
                <p id="api-key-scopes-error" role="alert" className="text-sm text-destructive">
                  {fieldState.error.message}
                </p>
              ) : null}
            </fieldset>
          )}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField
            control={form.control}
            name="expiresOn"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Expires on (optional)</FormLabel>
                <FormControl>
                  <Input type="date" min={bounds.min} max={bounds.max} {...field} />
                </FormControl>
                <FormDescription>
                  Leave empty for a key that lasts until you revoke it.
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="dailyCreditLimit"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Daily credit limit (optional)</FormLabel>
                <FormControl>
                  <Input
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={maximum}
                    step={1}
                    {...field}
                  />
                </FormControl>
                <FormDescription>
                  {`Leave empty to use the default limit. At most ${String(maximum)}.`}
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
        </div>
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {integrationsErrorMessage(failure)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={create.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={create.isPending} aria-busy={create.isPending}>
            {create.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Create key
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function CreateApiKeyDialog() {
  const [open, setOpen] = useState(false);
  const [created, setCreated] = useState<CreatedApiKey | null>(null);
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setCreated(null);
        }
      }}
    >
      <DialogTrigger asChild>
        <Button>
          <KeyRoundIcon aria-hidden="true" /> Create API key
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{created === null ? "Create an API key" : "Copy your API key"}</DialogTitle>
          <DialogDescription>
            {created === null
              ? "API keys let your own scripts and MCP clients such as Claude Code use Motionile with the permissions you choose."
              : `The key "${created.apiKey.name}" is ready.`}
          </DialogDescription>
        </DialogHeader>
        {created === null ? (
          open ? (
            <CreateApiKeyForm onCreated={setCreated} />
          ) : null
        ) : (
          <>
            <SecretReveal
              label="API key"
              value={created.key}
              warning="This is the only time the key is shown. Copy it now and store it somewhere safe, such as a password manager. Anyone with the key can act with its permissions."
            />
            <DialogFooter>
              <DialogClose asChild>
                <Button type="button">Done</Button>
              </DialogClose>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
