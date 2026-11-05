"use client";

import { Loader2Icon, RefreshCwIcon, ShieldCheckIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  AccountStatusBadge,
  statusGuidance,
} from "@/features/publishing/components/account-status-badge";
import { ConnectedAvatar } from "@/features/publishing/components/connected-avatar";
import {
  accountLabel,
  DisconnectAccountButton,
} from "@/features/publishing/components/disconnect-account-button";
import { KeyConnectDialog } from "@/features/publishing/components/key-connect-dialog";
import { publishingErrorMessage } from "@/features/publishing/errors";
import { useValidateAccount } from "@/features/publishing/hooks/use-accounts";
import { useStartOAuth } from "@/features/publishing/hooks/use-oauth-connect";
import { platformInfo, variantForAccount } from "@/features/publishing/platforms";
import type { PlatformInfo, PublishingAccount } from "@/features/publishing/types/publishing.types";
import { formatDateTime } from "@/lib/utils/format";

function ReconnectButton({ account }: { account: PublishingAccount }) {
  const platform: PlatformInfo = platformInfo[account.platform];
  const start = useStartOAuth();
  const label = `Reconnect ${accountLabel(account)}`;
  const button = (
    <Button
      type="button"
      size="sm"
      aria-label={label}
      disabled={start.isPending || start.isSuccess}
      onClick={
        platform.method === "oauth"
          ? () => {
              start.mutate({
                platform: account.platform,
                variant: variantForAccount(account.platform, account.accountType ?? null),
              });
            }
          : undefined
      }
    >
      {start.isPending ? (
        <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
      ) : (
        <RefreshCwIcon aria-hidden="true" />
      )}
      Reconnect
    </Button>
  );
  return (
    <>
      {platform.method === "key" && platform.keyForm !== null ? (
        <KeyConnectDialog platform={platform} keyForm={platform.keyForm} trigger={button} />
      ) : (
        button
      )}
      {start.isError ? (
        <p role="alert" className="basis-full text-sm text-destructive">
          {publishingErrorMessage(start.error)}
        </p>
      ) : null}
    </>
  );
}

const joinParts = (parts: readonly (string | null | undefined)[]): string =>
  parts.filter((part) => part !== null && part !== undefined && part !== "").join(" · ");

export function AccountCard({ account }: { account: PublishingAccount }) {
  const validate = useValidateAccount();
  const name = account.displayName ?? account.handle ?? platformInfo[account.platform].name;
  const label = accountLabel(account);
  const guidance = statusGuidance[account.status];
  const needsReconnect = account.status !== "active";
  return (
    <li>
      <article
        aria-label={label}
        className="flex flex-col gap-4 rounded-lg border bg-surface p-5 sm:flex-row sm:items-start sm:justify-between"
      >
        <div className="flex min-w-0 gap-3">
          <ConnectedAvatar name={name} url={account.avatarUrl} size="lg" />
          <div className="min-w-0 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="truncate font-medium">{name}</h3>
              <AccountStatusBadge status={account.status} />
            </div>
            <p className="text-sm text-muted-foreground">
              {joinParts([
                platformInfo[account.platform].name,
                account.handle,
                account.accountType,
              ])}
            </p>
            {guidance === null ? null : <p className="text-sm text-destructive">{guidance}</p>}
            <p className="font-mono text-xs text-muted-foreground">
              {account.lastValidatedAt === null || account.lastValidatedAt === undefined
                ? "Not checked yet"
                : `Last checked ${formatDateTime(account.lastValidatedAt)}`}
            </p>
            {account.scopes.length === 0 ? null : (
              <details className="text-sm text-subtle-foreground">
                <summary className="cursor-pointer rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none">
                  {`Permissions (${String(account.scopes.length)})`}
                </summary>
                <ul
                  aria-label={`Permissions granted for ${label}`}
                  className="mt-2 space-y-1 font-mono text-xs break-all"
                >
                  {account.scopes.map((scope) => (
                    <li key={scope}>{scope}</li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2 sm:justify-end">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={validate.isPending}
            aria-busy={validate.isPending}
            onClick={() => {
              validate.mutate(account.id, {
                onSuccess: () => toast.success(`${label} is working`),
                onError: (error) => toast.error(publishingErrorMessage(error)),
              });
            }}
          >
            {validate.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : (
              <ShieldCheckIcon aria-hidden="true" />
            )}
            Check now <span className="sr-only">{`(${label})`}</span>
          </Button>
          {needsReconnect ? <ReconnectButton account={account} /> : null}
          <DisconnectAccountButton account={account} />
        </div>
      </article>
    </li>
  );
}
