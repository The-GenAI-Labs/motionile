"use client";

import { CompassIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useOnboarding } from "@/features/onboarding/hooks/use-onboarding";
import { stageTips } from "@/features/onboarding/schemas/onboarding.schema";
import type { GuideStage } from "@/features/onboarding/types/onboarding.types";

export function FirstRunTip({ stage }: { stage: GuideStage }) {
  const onboarding = useOnboarding();
  if (!onboarding.hydrated || !onboarding.guideStarted || onboarding.guideDismissed) {
    return null;
  }
  const tip = stageTips[stage];
  return (
    <aside
      aria-label="Guided first video"
      className="flex flex-col gap-3 rounded-lg border bg-surface p-4 sm:flex-row sm:items-start sm:justify-between"
    >
      <div className="flex gap-3">
        <CompassIcon aria-hidden="true" className="mt-0.5 size-5 shrink-0" />
        <div className="space-y-1">
          <h2 className="text-sm font-semibold">{tip.title}</h2>
          <p className="text-sm text-subtle-foreground">{tip.body}</p>
        </div>
      </div>
      <Button variant="ghost" size="sm" className="shrink-0" onClick={onboarding.dismissGuide}>
        {stage === "completed" ? "Finish the tour" : "Hide tips"}
      </Button>
    </aside>
  );
}
