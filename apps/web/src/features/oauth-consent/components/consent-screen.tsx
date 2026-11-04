"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import {
  CoinsIcon,
  Loader2Icon,
  MonitorIcon,
  PencilLineIcon,
  ShieldCheckIcon,
  TriangleAlertIcon,
} from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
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
import { Skeleton } from "@/components/ui/skeleton";
import { isScopeName } from "@/features/integrations/scopes";
import { oauthConsentErrorMessage } from "@/features/oauth-consent/errors";
import {
  useApproveConsent,
  useConsentRequest,
  useDenyConsent,
} from "@/features/oauth-consent/hooks/use-consent-request";
import { leaveForClient } from "@/features/oauth-consent/navigate";
import {
  consentErrorMessage,
  consentFormSchema,
  type ConsentFormValues,
  initialConsentValues,
  isSafeClientRedirect,
} from "@/features/oauth-consent/schemas/oauth-consent.schema";
import type {
  ConsentClient,
  ConsentRequest,
  ConsentScope,
} from "@/features/oauth-consent/types/oauth-consent.types";
import { ApiError } from "@/lib/api/api-error";
import { formatDate } from "@/lib/utils/format";

export function ConsentProblem({ message }: { message: string }) {
  return (
    <div className="space-y-3">
      <h1 className="text-2xl font-semibold">Connection not completed</h1>
      <p role="alert" className="text-subtle-foreground">
        {message}
      </p>
    </div>
  );
}

function ClientIdentity({ client }: { client: ConsentClient }) {
  return (
    <div className="space-y-3">
      <dl className="grid gap-2 rounded-lg border bg-background p-4 text-sm">
        <div>
          <dt className="text-muted-foreground">App</dt>
          <dd className="font-medium">{client.name}</dd>
        </div>
        {client.clientHost === null ? null : (
          <div>
            <dt className="text-muted-foreground">Published by</dt>
            <dd className="font-mono break-all">{client.clientHost}</dd>
          </div>
        )}
        <div>
          <dt className="text-muted-foreground">Sends you back to</dt>
          <dd className="font-mono text-base break-all text-foreground">{client.redirectHost}</dd>
        </div>
      </dl>
      {client.verified ? (
        <Badge variant="success">
          <ShieldCheckIcon aria-hidden="true" /> Verified by Motionile
        </Badge>
      ) : (
        <div
          role="note"
          aria-label="Unverified app"
          className="flex gap-3 rounded-lg border border-destructive/60 bg-destructive/10 p-3 text-sm"
        >
          <TriangleAlertIcon
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-destructive"
          />
          <p>
            <strong className="font-semibold">Motionile has not verified this app.</strong> Only
            continue if you started this connection yourself and you trust{" "}
            <span className="font-mono">{client.redirectHost}</span>.
          </p>
        </div>
      )}
      {client.localhostOnly ? (
        <div
          role="note"
          aria-label="App on this device"
          className="flex gap-3 rounded-lg border p-3 text-sm"
        >
          <MonitorIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <p>
            This app runs on your own device and receives the connection at{" "}
            <span className="font-mono">{client.redirectHost}</span>. Continue only if you are
            running it yourself, for example Claude Code in a terminal.
          </p>
        </div>
      ) : null}
    </div>
  );
}

function ScopeOption({
  scope,
  checked,
  onChange,
}: {
  scope: ConsentScope;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const id = `consent-scope-${scope.scope.replace(/[^a-z0-9]/gi, "-")}`;
  return (
    <li className="flex gap-3 rounded-md border p-3">
      <Checkbox
        id={id}
        checked={checked}
        onCheckedChange={(value) => {
          onChange(value === true);
        }}
        aria-describedby={`${id}-description`}
      />
      <div className="space-y-1">
        <Label htmlFor={id}>{scope.label}</Label>
        <p id={`${id}-description`} className="text-sm text-muted-foreground">
          {scope.description}
        </p>
        {scope.spendsCredits || scope.writes ? (
          <div className="flex flex-wrap gap-1.5">
            {scope.spendsCredits ? (
              <Badge variant="outline">
                <CoinsIcon aria-hidden="true" /> Spends credits
              </Badge>
            ) : null}
            {scope.writes ? (
              <Badge variant="outline">
                <PencilLineIcon aria-hidden="true" /> Makes changes
              </Badge>
            ) : null}
          </div>
        ) : null}
      </div>
    </li>
  );
}

type Decision = "approve" | "deny";

function ConsentForm({ request }: { request: ConsentRequest }) {
  const approve = useApproveConsent(request.requestId);
  const deny = useDenyConsent(request.requestId);
  const [failure, setFailure] = useState<string | null>(null);
  const [leaving, setLeaving] = useState<Decision | null>(null);
  const { client } = request;
  const maximum = request.dailyCreditLimit.maximum;
  const form = useForm<ConsentFormValues>({
    resolver: zodResolver(consentFormSchema(maximum)),
    defaultValues: initialConsentValues(request),
  });
  const busy = approve.isPending || deny.isPending || leaving !== null;

  const follow = (decision: Decision, redirectUrl: string) => {
    if (!isSafeClientRedirect(redirectUrl, client)) {
      setFailure(
        "Motionile could not send you back to the app safely. Go back to the app and connect again.",
      );
      return;
    }
    setLeaving(decision);
    leaveForClient(redirectUrl);
  };

  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      const result = await approve.mutateAsync({
        scopes: values.scopes.filter(isScopeName),
        dailyCreditLimit: Number(values.dailyCreditLimit),
      });
      follow("approve", result.redirectUrl);
    } catch (error) {
      setFailure(oauthConsentErrorMessage(error));
    }
  });

  const refuse = async () => {
    setFailure(null);
    try {
      const result = await deny.mutateAsync();
      follow("deny", result.redirectUrl);
    } catch (error) {
      setFailure(oauthConsentErrorMessage(error));
    }
  };

  return (
    <Form {...form}>
      <form
        noValidate
        aria-label={`Connect ${client.name}`}
        className="space-y-6"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        {request.existingGrant === null ? null : (
          <p className="rounded-md border bg-background p-3 text-sm text-subtle-foreground">
            {`You connected ${client.name} on ${formatDate(request.existingGrant.connectedAt)}. Approving again replaces its permissions and limit.`}
          </p>
        )}
        <FormField
          control={form.control}
          name="scopes"
          render={({ field, fieldState }) => (
            <fieldset
              className="space-y-3"
              aria-describedby={fieldState.error ? "consent-scopes-error" : undefined}
            >
              <legend className="font-medium">{`${client.name} asks to:`}</legend>
              <p className="text-sm text-muted-foreground">
                Untick anything you do not want to allow. The app only gets what stays ticked.
              </p>
              <ul className="space-y-2">
                {request.scopes.map((scope) => (
                  <ScopeOption
                    key={scope.scope}
                    scope={scope}
                    checked={field.value.includes(scope.scope)}
                    onChange={(checked) => {
                      field.onChange(
                        checked
                          ? [...field.value, scope.scope]
                          : field.value.filter((value) => value !== scope.scope),
                      );
                    }}
                  />
                ))}
              </ul>
              {fieldState.error ? (
                <p id="consent-scopes-error" role="alert" className="text-sm text-destructive">
                  {fieldState.error.message}
                </p>
              ) : null}
            </fieldset>
          )}
        />
        <FormField
          control={form.control}
          name="dailyCreditLimit"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Daily credit limit</FormLabel>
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
                {`The most credits ${client.name} can spend in any 24 hours, from 0 to ${String(maximum)}. You can change it later in Settings, Integrations.`}
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        {leaving === null ? null : (
          <p role="status" className="text-sm text-muted-foreground">
            {leaving === "approve"
              ? `Connected. Returning you to ${client.name}…`
              : `Connection denied. Returning you to ${client.name}…`}
          </p>
        )}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={() => {
              void refuse();
            }}
          >
            Deny
          </Button>
          <Button type="submit" disabled={busy} aria-busy={approve.isPending}>
            {approve.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Approve
          </Button>
        </div>
      </form>
    </Form>
  );
}

export function ConsentScreen({ requestId }: { requestId: string }) {
  const request = useConsentRequest(requestId);
  if (request.isPending) {
    return <Skeleton role="status" aria-label="Loading the connection request" className="h-96" />;
  }
  if (request.isError) {
    const normalized = ApiError.from(request.error);
    return (
      <ConsentProblem
        message={
          normalized.status === 404
            ? consentErrorMessage("oauth_request_not_found")
            : oauthConsentErrorMessage(request.error)
        }
      />
    );
  }
  const data = request.data;
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold">{`Connect ${data.client.name} to Motionile`}</h1>
        <p className="text-sm text-muted-foreground">
          {`This request expires at ${new Date(data.expiresAt).toLocaleTimeString()}.`}
        </p>
      </div>
      <ClientIdentity client={data.client} />
      <ConsentForm request={data} />
    </div>
  );
}
