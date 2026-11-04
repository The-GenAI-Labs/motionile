"use client";

import { Loader2Icon, RotateCcwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { PublicationFailure } from "@/features/publishing/components/publications/publication-failure";
import { useRetryTarget } from "@/features/publishing/hooks/use-publication-actions";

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
      {retry.isError ? <PublicationFailure error={retry.error} /> : null}
    </div>
  );
}
