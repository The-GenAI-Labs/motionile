"use client";

import { SparklesIcon } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";
import { useActiveJobs, useRecentVideos } from "@/features/library/hooks/use-library";
import { useOnboarding } from "@/features/onboarding/hooks/use-onboarding";
import { stageTips, suggestedTopics } from "@/features/onboarding/schemas/onboarding.schema";

export function FirstRunGuide() {
  const onboarding = useOnboarding();
  const recent = useRecentVideos();
  const active = useActiveJobs();
  const isNewAccount =
    recent.isSuccess && active.isSuccess && recent.data.length === 0 && active.data.length === 0;
  const visible = onboarding.hydrated && !onboarding.guideDismissed && isNewAccount;
  const { guideStarted, startGuide } = onboarding;
  useEffect(() => {
    if (visible && !guideStarted) {
      startGuide();
    }
  }, [visible, guideStarted, startGuide]);
  if (!visible) {
    return null;
  }
  return (
    <section
      aria-labelledby="first-run-title"
      className="space-y-5 rounded-xl border bg-surface p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 id="first-run-title" className="flex items-center gap-2 text-lg font-semibold">
            <SparklesIcon aria-hidden="true" className="size-5" /> Make your first video
          </h2>
          <p className="max-w-2xl text-sm text-subtle-foreground">
            Pick a suggested topic to see the whole journey once. We explain each step as you go.
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={onboarding.dismissGuide}>
          Skip the tour
        </Button>
      </div>
      <ol className="grid gap-3 text-sm sm:grid-cols-4">
        {Object.values(stageTips).map((tip) => (
          <li key={tip.title} className="rounded-md border bg-background p-3">
            <p className="font-medium">{tip.title.replace(/^Step \d of 4: /, "")}</p>
          </li>
        ))}
      </ol>
      <div className="space-y-2">
        <h3 className="text-sm font-medium">Suggested topics</h3>
        <ul className="flex flex-wrap gap-2">
          {suggestedTopics.map((topic) => (
            <li key={topic}>
              <Button asChild variant="outline" size="sm">
                <Link href={{ pathname: "/create", query: { query: topic } }}>{topic}</Link>
              </Button>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
