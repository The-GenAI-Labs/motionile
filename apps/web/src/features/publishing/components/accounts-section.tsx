"use client";

import { LinkIcon } from "lucide-react";

import { EmptyState } from "@/components/shared/empty-state";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { AccountCard } from "@/features/publishing/components/account-card";
import { publishingErrorMessage } from "@/features/publishing/errors";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";

interface AccountsSectionProps {
  accounts: readonly PublishingAccount[];
  isPending: boolean;
  isError: boolean;
  error: unknown;
  onRetry: () => void;
}

export function AccountsSection({
  accounts,
  isPending,
  isError,
  error,
  onRetry,
}: AccountsSectionProps) {
  return (
    <section aria-labelledby="connected-accounts-heading" className="space-y-4">
      <h2 id="connected-accounts-heading" className="text-xl font-semibold">
        Connected accounts
      </h2>
      {isPending ? <Skeleton aria-hidden="true" className="h-32" /> : null}
      {isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          <p>{publishingErrorMessage(error)}</p>
          <Button variant="outline" size="sm" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : null}
      {!isPending && !isError && accounts.length === 0 ? (
        <EmptyState
          headingLevel={3}
          icon={LinkIcon}
          title="No accounts connected yet"
          description="Connect a platform below. Motionile only posts when you press publish."
        />
      ) : null}
      {accounts.length > 0 ? (
        <ul aria-label="Connected accounts" className="space-y-3">
          {accounts.map((account) => (
            <AccountCard key={account.id} account={account} />
          ))}
        </ul>
      ) : null}
    </section>
  );
}
