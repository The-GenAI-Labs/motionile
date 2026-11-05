"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, PlusIcon } from "lucide-react";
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
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { adminIntegrationsErrorMessage } from "@/features/admin-integrations/errors";
import { useCreateClient } from "@/features/admin-integrations/hooks/use-admin-integrations";
import {
  AUTH_METHODS,
  authMethodLabels,
  buildClientInput,
  CLIENT_NAME_MAX,
  clientFormSchema,
  type ClientFormValues,
} from "@/features/admin-integrations/schemas/admin-integrations.schema";
import type { CreatedClient } from "@/features/admin-integrations/types/admin-integrations.types";

function CreateClientForm({ onCreated }: { onCreated: (created: CreatedClient) => void }) {
  const create = useCreateClient();
  const [failure, setFailure] = useState<string | null>(null);
  const form = useForm<ClientFormValues>({
    resolver: zodResolver(clientFormSchema),
    defaultValues: {
      name: "",
      redirectUris: "",
      tokenEndpointAuthMethod: "client_secret_basic",
      clientUri: "",
      verified: true,
    },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      onCreated(await create.mutateAsync(buildClientInput(values)));
    } catch (error) {
      setFailure(adminIntegrationsErrorMessage(error));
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
                <Input maxLength={CLIENT_NAME_MAX} autoComplete="off" {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="redirectUris"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Redirect addresses</FormLabel>
              <FormControl>
                <Textarea rows={3} spellCheck={false} className="font-mono text-xs" {...field} />
              </FormControl>
              <FormDescription>
                One per line. They must match exactly what the client sends.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="tokenEndpointAuthMethod"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Token endpoint authentication</FormLabel>
              <FormControl>
                <NativeSelect {...field}>
                  {AUTH_METHODS.map((method) => (
                    <option key={method} value={method}>
                      {authMethodLabels[method]}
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
          name="clientUri"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Website (optional)</FormLabel>
              <FormControl>
                <Input inputMode="url" autoComplete="off" {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="verified"
          render={({ field }) => (
            <div className="flex items-center gap-2">
              <Checkbox
                id="client-verified"
                checked={field.value}
                onCheckedChange={(checked) => {
                  field.onChange(checked === true);
                }}
              />
              <Label htmlFor="client-verified">Show as verified on the consent screen</Label>
            </div>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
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
            Create client
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function CreateClientDialog() {
  const [open, setOpen] = useState(false);
  const [created, setCreated] = useState<CreatedClient | null>(null);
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
          <PlusIcon aria-hidden="true" /> Create client
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{created === null ? "Create an MCP client" : "Client created"}</DialogTitle>
          <DialogDescription>
            {created === null
              ? "For an assistant that cannot register itself. Give its publisher the client ID and, for confidential clients, the secret."
              : `Client ID: ${created.client.clientId}`}
          </DialogDescription>
        </DialogHeader>
        {created === null ? (
          open ? (
            <CreateClientForm onCreated={setCreated} />
          ) : null
        ) : (
          <>
            {created.clientSecret === null ? (
              <p className="text-sm text-muted-foreground">
                This is a public client, so it has no secret.
              </p>
            ) : (
              <SecretReveal
                label="Client secret"
                value={created.clientSecret}
                warning="This is the only time the secret is shown. Send it to the publisher over a secure channel. If it is lost, create a new client."
              />
            )}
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
