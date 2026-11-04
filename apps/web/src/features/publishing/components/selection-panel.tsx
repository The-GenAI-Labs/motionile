"use client";

import { Loader2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { ConnectedAvatar } from "@/features/publishing/components/connected-avatar";
import { publishingErrorMessage } from "@/features/publishing/errors";
import { useChooseSelection, useSelection } from "@/features/publishing/hooks/use-selection";
import { platformName } from "@/features/publishing/platforms";
import type { SelectionCandidate } from "@/features/publishing/types/publishing.types";

interface SelectionPanelProps {
  selectionId: string;
  onDone: () => void;
}

const candidateName = (candidate: SelectionCandidate): string =>
  candidate.displayName ?? candidate.handle ?? candidate.externalAccountId;

const candidateDetail = (candidate: SelectionCandidate): string =>
  [candidate.handle, candidate.accountType]
    .filter((part) => part !== null && part !== undefined && part !== "")
    .join(" · ");

export function SelectionPanel({ selectionId, onDone }: SelectionPanelProps) {
  const selection = useSelection(selectionId);
  const choose = useChooseSelection();
  const [chosen, setChosen] = useState<readonly string[]>([]);

  if (selection.isPending) {
    return <Skeleton aria-hidden="true" className="h-40" />;
  }
  if (selection.isError) {
    return (
      <section aria-label="Choose accounts" className="space-y-3 rounded-lg border bg-surface p-5">
        <p role="alert" className="text-sm text-destructive">
          {publishingErrorMessage(selection.error)}
        </p>
        <Button type="button" variant="outline" size="sm" onClick={onDone}>
          Back to connections
        </Button>
      </section>
    );
  }

  const { candidates, platform } = selection.data;
  const name = platformName(platform);
  const toggle = (id: string, checked: boolean) => {
    setChosen(checked ? [...chosen, id] : chosen.filter((item) => item !== id));
  };
  const submit = () => {
    choose.mutate(
      { selectionId, externalAccountIds: chosen },
      {
        onSuccess: (result) => {
          toast.success(
            result.accounts.length === 1
              ? `${name} account connected`
              : `${String(result.accounts.length)} ${name} accounts connected`,
          );
          onDone();
        },
      },
    );
  };

  return (
    <section aria-label="Choose accounts" className="space-y-4 rounded-lg border bg-surface p-5">
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <fieldset className="space-y-3">
          <legend className="text-lg font-medium">{`Choose the ${name} accounts to connect`}</legend>
          <p className="text-sm text-muted-foreground">
            {`${name} returned more than one account. Motionile connects only the ones you tick, and you can disconnect them later.`}
          </p>
          <ul className="space-y-2">
            {candidates.map((candidate) => {
              const id = `candidate-${candidate.externalAccountId}`;
              return (
                <li key={candidate.externalAccountId} className="flex items-center gap-3">
                  <Checkbox
                    id={id}
                    checked={chosen.includes(candidate.externalAccountId)}
                    onCheckedChange={(next) => {
                      toggle(candidate.externalAccountId, next === true);
                    }}
                  />
                  <ConnectedAvatar name={candidateName(candidate)} url={candidate.avatarUrl} />
                  <Label htmlFor={id} className="flex flex-col items-start gap-0.5">
                    <span>{candidateName(candidate)}</span>
                    <span className="text-xs font-normal text-muted-foreground">
                      {candidateDetail(candidate)}
                    </span>
                  </Label>
                </li>
              );
            })}
          </ul>
        </fieldset>
        {choose.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {publishingErrorMessage(choose.error)}
          </p>
        ) : null}
        <div className="flex flex-wrap gap-2">
          <Button
            type="submit"
            disabled={chosen.length === 0 || choose.isPending}
            aria-busy={choose.isPending}
          >
            {choose.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            {chosen.length === 0
              ? "Connect selected accounts"
              : `Connect ${String(chosen.length)} selected`}
          </Button>
          <Button type="button" variant="outline" disabled={choose.isPending} onClick={onDone}>
            Cancel
          </Button>
        </div>
      </form>
    </section>
  );
}
