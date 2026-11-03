"use client";

import { Loader2Icon, RotateCcwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useRetryTarget } from "@/features/publishing/hooks/use-publication-actions";
import { publicationErrorMessage } from "@/features/publishing/publication-errors";

interface RetryTargetButtonProps {
  publicationId: string;
  targetId: string;
  platformName: string;
}

export function RetryTargetButton({
  publicationId,
  targetId,
  platformName,
}: RetryTargetButtonProps) {
  const retry = useRetryTarget(publicationId);
  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={retry.isPending}
        aria-busy={retry.isPending}
        aria-label={`Retry ${platformName}`}
        onClick={() => {
          retry.mutate(targetId);
        }}
      >
        {retry.isPending ? (
          <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        ) : (
          <RotateCcwIcon aria-hidden="true" />
        )}
        Retry
      </Button>
      <p className="text-xs text-muted-foreground">
        Retrying reserves the credits for this post again. They are charged only if it is published.
      </p>
      {retry.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {publicationErrorMessage(retry.error)}
        </p>
      ) : null}
    </div>
  );
}
