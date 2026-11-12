import { CheckIcon, MinusIcon } from "lucide-react";

import { type BillingInterval, intervalNouns } from "@/features/billing/plan-groups";
import type { PlanGroup } from "@/features/billing/types/billing.types";
import { formatCredits, formatPaise } from "@/lib/utils/format";

interface PlanComparisonProps {
  groups: readonly PlanGroup[];
  interval: BillingInterval;
}

export function PlanComparison({ groups, interval }: PlanComparisonProps) {
  const features = [
    ...new Set(groups.flatMap((group) => group.byInterval[interval]?.features ?? [])),
  ];
  const noun = intervalNouns[interval];
  return (
    <div className="overflow-x-auto rounded-2xl border border-foreground/10 bg-gradient-to-b from-surface to-ink">
      <table className="w-full min-w-[40rem] border-collapse text-sm">
        <caption className="sr-only">Compare plans, billed every {noun}</caption>
        <thead>
          <tr className="border-b border-foreground/10">
            <th scope="col" className="w-1/3 p-5 text-left align-bottom font-medium">
              <span className="block text-base">Find the plan that fits</span>
              <span className="mt-1 block text-xs font-normal text-muted-foreground">
                Prices include GST
              </span>
            </th>
            {groups.map((group, index) => {
              const product = group.byInterval[interval];
              return (
                <th
                  key={group.planKey}
                  scope="col"
                  className={
                    index === 1
                      ? "bg-brand/5 p-5 text-center align-bottom font-medium"
                      : "p-5 text-center align-bottom font-medium"
                  }
                >
                  <span className="block text-base">{group.name}</span>
                  <span className="mt-1 block font-mono text-lg text-foreground">
                    {product ? formatPaise(product.pricePaise) : "Not offered"}
                  </span>
                  <span className="block text-xs font-normal text-muted-foreground">
                    per {noun}
                  </span>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          <tr className="border-b border-foreground/10">
            <th scope="row" className="p-5 text-left font-normal text-subtle-foreground">
              Credits every {noun}
            </th>
            {groups.map((group, index) => {
              const product = group.byInterval[interval];
              return (
                <td
                  key={group.planKey}
                  className={
                    index === 1
                      ? "bg-brand/5 p-5 text-center font-mono"
                      : "p-5 text-center font-mono"
                  }
                >
                  {product ? formatCredits(product.creditsGranted) : "Not offered"}
                </td>
              );
            })}
          </tr>
          {features.map((feature) => (
            <tr key={feature} className="border-b border-foreground/10 last:border-b-0">
              <th scope="row" className="p-5 text-left font-normal text-subtle-foreground">
                {feature}
              </th>
              {groups.map((group, index) => {
                const included = group.byInterval[interval]?.features.includes(feature) ?? false;
                return (
                  <td
                    key={group.planKey}
                    className={index === 1 ? "bg-brand/5 p-5 text-center" : "p-5 text-center"}
                  >
                    {included ? (
                      <span role="img" aria-label="Included" className="inline-flex">
                        <CheckIcon aria-hidden="true" className="size-4 text-brand" />
                      </span>
                    ) : (
                      <span role="img" aria-label="Not included" className="inline-flex">
                        <MinusIcon aria-hidden="true" className="size-4 text-muted-foreground" />
                      </span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
