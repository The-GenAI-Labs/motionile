import Link from "next/link";

import { Button } from "@/components/ui/button";
import { composerErrorMessage } from "@/features/publish-composer/errors";
import { needsReconnect } from "@/features/publish-composer/limits";
import type { AccountLimitsState } from "@/features/publishing/hooks/use-account-limits";

interface LimitsStatusProps {
  state: AccountLimitsState | undefined;
  accountName: string;
  platformName: string;
}

export function LimitsStatus({ state, accountName, platformName }: LimitsStatusProps) {
  if (state === undefined || state.isPending) {
    return (
      <p role="status" className="text-xs text-muted-foreground">
        {`Checking what ${platformName} allows for ${accountName}.`}
      </p>
    );
  }
  if (!state.isError) {
    return null;
  }
  if (needsReconnect(state.error)) {
    return (
      <div role="alert" className="space-y-1 text-sm text-destructive">
        <p>{`${platformName} needs you to reconnect ${accountName} before you can publish.`}</p>
        <Link
          href="/settings/connections"
          aria-label={`Reconnect ${accountName}`}
          className="rounded-sm text-foreground underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
        >
          Reconnect
        </Link>
      </div>
    );
  }
  return (
    <div role="alert" className="space-y-2 text-sm text-destructive">
      <p>{`${platformName} limits for ${accountName} could not be loaded. ${composerErrorMessage(state.error)}`}</p>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={state.isFetching}
        onClick={state.refetch}
      >
        Try again
      </Button>
    </div>
  );
}
