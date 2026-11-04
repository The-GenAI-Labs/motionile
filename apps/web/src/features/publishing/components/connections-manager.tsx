"use client";

import { useRouter } from "next/navigation";

import { AccountsSection } from "@/features/publishing/components/accounts-section";
import { ConnectionResult } from "@/features/publishing/components/connection-result";
import { PlatformGroups } from "@/features/publishing/components/platform-groups";
import { SelectionPanel } from "@/features/publishing/components/selection-panel";
import { useAllAccounts } from "@/features/publishing/hooks/use-accounts";
import { CONNECTIONS_PATH } from "@/features/publishing/schemas/publishing.schema";
import type { ConnectionCallback } from "@/features/publishing/types/publishing.types";

interface ConnectionsManagerProps {
  callback: ConnectionCallback | null;
}

export function ConnectionsManager({ callback }: ConnectionsManagerProps) {
  const router = useRouter();
  const accounts = useAllAccounts();
  const clearCallback = () => {
    router.replace(CONNECTIONS_PATH);
  };
  return (
    <div className="space-y-10">
      {callback === null ? null : callback.result === "selection" && callback.selection !== null ? (
        <SelectionPanel selectionId={callback.selection} onDone={clearCallback} />
      ) : (
        <ConnectionResult callback={callback} onDismiss={clearCallback} />
      )}
      <AccountsSection
        accounts={accounts.accounts}
        isPending={accounts.isPending}
        isError={accounts.isError}
        error={accounts.error}
        onRetry={() => {
          void accounts.refetch();
        }}
      />
      <PlatformGroups accounts={accounts.accounts} />
      <p className="text-sm text-muted-foreground">
        Platform names and logos belong to their owners. Motionile is not affiliated with or
        endorsed by them, and only publishes to your accounts when you ask it to.
      </p>
    </div>
  );
}
