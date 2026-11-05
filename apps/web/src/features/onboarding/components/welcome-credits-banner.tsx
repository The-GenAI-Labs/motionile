"use client";

import { GiftIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useLedger } from "@/features/credits/hooks/use-credit-history";
import { useOnboarding } from "@/features/onboarding/hooks/use-onboarding";
import { isRecentGrant } from "@/features/onboarding/schemas/onboarding.schema";
import { formatCredits } from "@/lib/utils/format";

export function WelcomeCreditsBanner() {
  const onboarding = useOnboarding();
  const ledger = useLedger();
  const [now] = useState(() => Date.now());
  const grant = ledger.data?.pages[0]?.items.find(
    (entry) =>
      entry.reason === "promo_grant" && entry.delta > 0 && isRecentGrant(entry.createdAt, now),
  );
  if (!onboarding.hydrated || grant === undefined || onboarding.welcomeDismissedFor === grant.id) {
    return null;
  }
  return (
    <section
      role="status"
      aria-label="Welcome credits"
      className="flex flex-col gap-3 rounded-lg border bg-surface p-4 sm:flex-row sm:items-center sm:justify-between"
    >
      <p className="flex items-center gap-3 text-sm">
        <GiftIcon aria-hidden="true" className="size-5 shrink-0 text-success" />
        <span>
          <strong className="font-semibold">{`${formatCredits(grant.delta)} welcome credits`}</strong>{" "}
          were added to your account. Use them for your first videos.
        </span>
      </p>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => {
          onboarding.dismissWelcome(grant.id);
        }}
      >
        Dismiss
      </Button>
    </section>
  );
}
