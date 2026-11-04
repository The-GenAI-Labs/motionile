"use client";

import { RefreshCwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PlatformCard } from "@/features/publishing/components/platform-card";
import { publishingErrorMessage } from "@/features/publishing/errors";
import { usePlatformAvailability } from "@/features/publishing/hooks/use-platform-availability";
import {
  platformKindDescriptions,
  platformKindLabels,
  platformKinds,
  platformsOfKind,
} from "@/features/publishing/platforms";
import type { Platform, PublishingAccount } from "@/features/publishing/types/publishing.types";

interface PlatformGroupsProps {
  accounts: readonly PublishingAccount[];
}

const countFor = (accounts: readonly PublishingAccount[], platform: Platform): number =>
  accounts.filter((account) => account.platform === platform).length;

export function PlatformGroups({ accounts }: PlatformGroupsProps) {
  const availability = usePlatformAvailability();
  if (availability.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{`Could not check which platforms are ready. ${publishingErrorMessage(availability.error)}`}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void availability.refetch();
          }}
        >
          <RefreshCwIcon aria-hidden="true" /> Try again
        </Button>
      </div>
    );
  }
  if (!availability.isReady) {
    return <Skeleton aria-hidden="true" className="h-64" />;
  }
  return (
    <div className="space-y-10">
      {platformKinds.map((kind) => (
        <section key={kind} aria-labelledby={`kind-${kind}-heading`} className="space-y-4">
          <div>
            <h2 id={`kind-${kind}-heading`} className="text-xl font-semibold">
              {platformKindLabels[kind]}
            </h2>
            <p className="text-sm text-muted-foreground">{platformKindDescriptions[kind]}</p>
          </div>
          <ul className="grid gap-4 md:grid-cols-2">
            {platformsOfKind(kind).map((platform) => (
              <PlatformCard
                key={platform.id}
                platform={platform}
                available={availability.isAvailable(platform.id)}
                connectedCount={countFor(accounts, platform.id)}
              />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
