"use client";

import { useQueryClient } from "@tanstack/react-query";
import { CircleCheckIcon, CircleXIcon, Loader2Icon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { mcpConfirmationErrorMessage } from "@/features/mcp-confirmations/errors";
import {
  useConfirmAction,
  useDeclineAction,
  useMcpConfirmation,
} from "@/features/mcp-confirmations/hooks/use-mcp-confirmation";
import { mcpConfirmationKeys } from "@/features/mcp-confirmations/query-keys";
import {
  failureMessages,
  toolLabel,
} from "@/features/mcp-confirmations/schemas/mcp-confirmations.schema";
import type {
  ConfirmationResult,
  PendingConfirmation,
} from "@/features/mcp-confirmations/types/mcp-confirmations.types";
import { formatDateTime } from "@/lib/utils/format";

type Outcome = { kind: "result"; result: ConfirmationResult } | { kind: "declined" };

function OutcomePanel({ outcome, clientName }: { outcome: Outcome; clientName: string }) {
  if (outcome.kind === "declined") {
    return (
      <section
        role="status"
        aria-label="Declined"
        className="space-y-2 rounded-xl border bg-surface p-6"
      >
        <h2 className="flex items-center gap-2 font-semibold">
          <CircleXIcon aria-hidden="true" className="size-5" /> Declined
        </h2>
        <p className="text-subtle-foreground">
          {`Nothing happened. You can return to ${clientName}.`}
        </p>
      </section>
    );
  }
  const { result } = outcome;
  if (result.status === "done") {
    return (
      <section
        role="status"
        aria-label="Done"
        className="space-y-2 rounded-xl border bg-surface p-6"
      >
        <h2 className="flex items-center gap-2 font-semibold">
          <CircleCheckIcon aria-hidden="true" className="size-5 text-success" /> Done
        </h2>
        <p className="whitespace-pre-wrap text-subtle-foreground">{result.message}</p>
        <p className="text-sm text-muted-foreground">{`You can return to ${clientName}.`}</p>
      </section>
    );
  }
  const guidance =
    result.errorCode === null || result.errorCode === undefined
      ? undefined
      : failureMessages[result.errorCode];
  return (
    <section
      role="alert"
      aria-label="Not completed"
      className="space-y-2 rounded-xl border border-destructive/60 p-6"
    >
      <h2 className="flex items-center gap-2 font-semibold">
        <CircleXIcon aria-hidden="true" className="size-5 text-destructive" /> Not completed
      </h2>
      <p className="whitespace-pre-wrap text-subtle-foreground">{result.message}</p>
      {guidance === undefined ? null : <p className="text-sm">{guidance}</p>}
      {result.errorCode === "insufficient_credits" ? (
        <Button asChild variant="outline" size="sm">
          <Link href="/billing/credits">Buy credits</Link>
        </Button>
      ) : null}
    </section>
  );
}

function PendingAction({ token, pending }: { token: string; pending: PendingConfirmation }) {
  const client = useQueryClient();
  const confirm = useConfirmAction(token);
  const decline = useDeclineAction(token);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const clientName = pending.clientName ?? "your assistant";
  const busy = confirm.isPending || decline.isPending;

  const refreshAccountData = () =>
    client.invalidateQueries({
      predicate: (query) => query.queryKey[0] !== mcpConfirmationKeys.all[0],
    });

  if (outcome !== null) {
    return <OutcomePanel outcome={outcome} clientName={clientName} />;
  }
  return (
    <section
      aria-labelledby="pending-action-title"
      className="space-y-5 rounded-xl border bg-surface p-6"
    >
      <div className="space-y-1">
        <p className="font-mono text-xs tracking-[0.2em] text-muted-foreground uppercase">
          {toolLabel(pending.tool)}
        </p>
        <h2 id="pending-action-title" className="text-xl font-semibold">
          {pending.title}
        </h2>
        <p className="text-sm text-muted-foreground">
          {`Requested by ${clientName}. This link expires ${formatDateTime(pending.expiresAt)}.`}
        </p>
      </div>
      <div className="space-y-1">
        <h3 className="text-sm font-medium">What will happen</h3>
        <p className="rounded-md border bg-background p-4 text-sm whitespace-pre-wrap">
          {pending.message}
        </p>
      </div>
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => {
            setFailure(null);
            decline.mutate(undefined, {
              onSuccess: () => {
                setOutcome({ kind: "declined" });
              },
              onError: (error) => {
                setFailure(mcpConfirmationErrorMessage(error));
              },
            });
          }}
        >
          Decline
        </Button>
        <Button
          disabled={busy}
          aria-busy={confirm.isPending}
          onClick={() => {
            setFailure(null);
            confirm.mutate(undefined, {
              onSuccess: (result) => {
                setOutcome({ kind: "result", result });
                if (result.status === "done") {
                  void refreshAccountData();
                }
              },
              onError: (error) => {
                setFailure(mcpConfirmationErrorMessage(error));
              },
            });
          }}
        >
          {confirm.isPending ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : null}
          Confirm
        </Button>
      </div>
    </section>
  );
}

export function ConfirmationView({ token }: { token: string }) {
  const pending = useMcpConfirmation(token);
  if (pending.isPending) {
    return <Skeleton role="status" aria-label="Loading the request" className="h-64" />;
  }
  if (pending.isError) {
    return (
      <div role="alert" className="space-y-3 rounded-xl border bg-surface p-6">
        <p>{mcpConfirmationErrorMessage(pending.error)}</p>
        <Button asChild variant="outline" size="sm">
          <Link href="/dashboard">Go to your dashboard</Link>
        </Button>
      </div>
    );
  }
  return <PendingAction token={token} pending={pending.data} />;
}
