"use client";

import { useState } from "react";

import { CheckoutLink } from "@/features/billing/components/checkout-link";
import { IntervalToggle } from "@/features/billing/components/interval-toggle";
import { PlanComparison } from "@/features/billing/components/plan-comparison";
import { PricingPlanCard } from "@/features/billing/components/pricing-plan-card";
import {
  availableIntervals,
  type BillingInterval,
  groupPlans,
  planCheckoutPath,
} from "@/features/billing/plan-groups";
import type { Product } from "@/features/billing/types/billing.types";

interface PricingPlansProps {
  subscriptions: readonly Product[];
}

const FEATURED_POSITION = 1;

export function PricingPlans({ subscriptions }: PricingPlansProps) {
  const groups = groupPlans(subscriptions);
  const intervals = availableIntervals(groups);
  const [interval, setInterval] = useState<BillingInterval>(intervals[0] ?? "month");

  if (groups.length === 0) {
    return (
      <p className="text-center text-sm text-muted-foreground">
        Subscriptions are not available right now. Credit packs are available below.
      </p>
    );
  }

  const featuredPosition = groups.length > 1 ? FEATURED_POSITION : 0;

  return (
    <div className="flex flex-col gap-10">
      {intervals.length > 1 ? (
        <div className="flex justify-center">
          <IntervalToggle
            value={interval}
            onChange={setInterval}
            intervals={intervals}
            appearance="pill"
          />
        </div>
      ) : null}
      <ul className="mx-auto grid w-full max-w-6xl gap-5 md:grid-cols-2 lg:grid-cols-3">
        {groups.map((group, index) => {
          const product = group.byInterval[interval];
          const featured = index === featuredPosition;
          return (
            <li key={group.planKey} className="scroll-reveal">
              <PricingPlanCard
                group={group}
                interval={interval}
                position={index}
                featured={featured}
                action={
                  product ? (
                    <CheckoutLink
                      path={planCheckoutPath(product.code)}
                      variant={featured ? "brand" : "glass"}
                      size="pill"
                    >
                      Choose {group.name}
                    </CheckoutLink>
                  ) : null
                }
              />
            </li>
          );
        })}
      </ul>
      <section aria-labelledby="compare-title" className="mx-auto mt-16 w-full max-w-6xl">
        <h3
          id="compare-title"
          className="scroll-reveal text-center text-3xl font-semibold tracking-tight sm:text-4xl"
        >
          Compare plans
        </h3>
        <div className="scroll-reveal mt-8">
          <PlanComparison groups={groups} interval={interval} />
        </div>
      </section>
    </div>
  );
}
