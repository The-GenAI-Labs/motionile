import { BuildingIcon, CheckIcon, type LucideIcon, RocketIcon, SparklesIcon } from "lucide-react";
import type { ReactNode } from "react";

import { type BillingInterval, intervalNouns } from "@/features/billing/plan-groups";
import type { PlanGroup } from "@/features/billing/types/billing.types";
import { formatCredits, formatPaise } from "@/lib/utils/format";

const planIcons: readonly LucideIcon[] = [SparklesIcon, RocketIcon, BuildingIcon];

const iconTiles = [
  "border-foreground/15 bg-gradient-to-br from-foreground/20 to-foreground/5 text-foreground",
  "border-brand/40 bg-gradient-to-br from-brand to-brand-strong text-brand-foreground",
  "border-brand/30 bg-gradient-to-br from-brand/40 to-brand/10 text-brand",
] as const;

interface PricingPlanCardProps {
  group: PlanGroup;
  interval: BillingInterval;
  position: number;
  featured: boolean;
  action?: ReactNode;
}

export function PricingPlanCard({
  group,
  interval,
  position,
  featured,
  action,
}: PricingPlanCardProps) {
  const product = group.byInterval[interval];
  const headingId = `plan-${group.planKey}`;
  const Icon = planIcons[position % planIcons.length] ?? SparklesIcon;
  return (
    <article
      aria-labelledby={headingId}
      className={
        featured
          ? "relative flex h-full flex-col overflow-hidden rounded-2xl border border-brand/40 bg-gradient-to-b from-elevated to-surface p-6 shadow-2xl shadow-brand/15"
          : "relative flex h-full flex-col overflow-hidden rounded-2xl border border-foreground/10 bg-gradient-to-b from-surface to-ink p-6"
      }
    >
      <div
        aria-hidden="true"
        className={
          featured
            ? "absolute -top-24 left-1/2 h-48 w-72 -translate-x-1/2 rounded-full bg-brand/25 blur-3xl"
            : "absolute -top-24 left-1/2 h-48 w-72 -translate-x-1/2 rounded-full bg-foreground/5 blur-3xl"
        }
      />
      <div className="relative flex items-start justify-between gap-2">
        <span
          aria-hidden="true"
          className={`grid size-10 place-items-center rounded-xl border ${iconTiles[position % iconTiles.length] ?? ""}`}
        >
          <Icon className="size-5" />
        </span>
        {featured ? (
          <span className="rounded-full border border-brand/40 bg-brand/15 px-2.5 py-1 text-xs font-medium text-brand">
            Recommended
          </span>
        ) : null}
      </div>
      <h3 id={headingId} className="relative mt-5 text-lg font-semibold">
        {group.name}
      </h3>
      {product ? (
        <>
          <div className="relative mt-3">
            <p className="flex items-baseline gap-1">
              <span className="font-mono text-4xl font-semibold tracking-tight">
                {formatPaise(product.pricePaise)}
              </span>
              <span className="text-sm text-muted-foreground">per {intervalNouns[interval]}</span>
            </p>
            <p className="mt-1 text-xs text-muted-foreground">incl. GST</p>
          </div>
          <p className="relative mt-4 text-sm text-subtle-foreground">
            {formatCredits(product.creditsGranted)} credits every {intervalNouns[interval]}
          </p>
          {product.description ? (
            <p className="relative mt-1 text-sm text-muted-foreground">{product.description}</p>
          ) : null}
          {action ? <div className="relative mt-6">{action}</div> : null}
          <p className="relative mt-6 flex items-center gap-3 text-xs text-muted-foreground">
            <span aria-hidden="true" className="h-px flex-1 bg-foreground/10" />
            What&apos;s included
            <span aria-hidden="true" className="h-px flex-1 bg-foreground/10" />
          </p>
          <ul className="relative mt-4 flex flex-1 flex-col gap-2.5 text-sm text-subtle-foreground">
            <li className="flex items-start gap-2.5">
              <CheckIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-brand" />
              {formatCredits(product.creditsGranted)} credits every {intervalNouns[interval]}
            </li>
            {product.features.map((feature) => (
              <li key={feature} className="flex items-start gap-2.5">
                <CheckIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-brand" />
                {feature}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="relative mt-3 flex-1 text-sm text-muted-foreground">
          This plan is not offered with {intervalNouns[interval]}ly billing.
        </p>
      )}
    </article>
  );
}
