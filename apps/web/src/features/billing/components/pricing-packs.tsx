import { CoinsIcon } from "lucide-react";

import { CheckoutLink } from "@/features/billing/components/checkout-link";
import { packCheckoutPath } from "@/features/billing/plan-groups";
import type { Product } from "@/features/billing/types/billing.types";
import { formatCredits, formatPaise } from "@/lib/utils/format";

interface PricingPacksProps {
  packs: readonly Product[];
}

export function PricingPacks({ packs }: PricingPacksProps) {
  if (packs.length === 0) {
    return (
      <p className="text-center text-sm text-muted-foreground">
        Credit packs are not available right now. Please check back soon.
      </p>
    );
  }
  return (
    <ul className="mx-auto grid w-full max-w-6xl gap-5 md:grid-cols-3">
      {packs.map((pack) => {
        const headingId = `pack-${pack.code}`;
        return (
          <li key={pack.code} className="scroll-reveal">
            <article
              aria-labelledby={headingId}
              className="group flex h-full flex-col gap-4 rounded-2xl border border-foreground/10 bg-gradient-to-b from-surface to-ink p-6 transition-colors hover:border-brand/40"
            >
              <div className="flex items-center gap-3">
                <span
                  aria-hidden="true"
                  className="grid size-10 place-items-center rounded-xl border border-brand/30 bg-brand/10 text-brand"
                >
                  <CoinsIcon className="size-5" />
                </span>
                <h3 id={headingId} className="text-lg font-semibold">
                  {pack.name}
                </h3>
              </div>
              <div>
                <p className="font-mono text-3xl font-semibold tracking-tight">
                  {formatPaise(pack.pricePaise)}
                </p>
                <p className="mt-1 text-xs text-muted-foreground">incl. GST, one-time payment</p>
              </div>
              <p className="text-sm text-subtle-foreground">
                {formatCredits(pack.creditsGranted)} credits that never expire
              </p>
              {pack.description ? (
                <p className="text-sm text-muted-foreground">{pack.description}</p>
              ) : null}
              <ul className="flex flex-1 list-disc flex-col gap-1 pl-5 text-sm text-subtle-foreground marker:text-brand">
                {pack.features.map((feature) => (
                  <li key={feature}>{feature}</li>
                ))}
              </ul>
              <CheckoutLink path={packCheckoutPath(pack.code)} variant="glass" size="pill">
                Buy {pack.name}
              </CheckoutLink>
            </article>
          </li>
        );
      })}
    </ul>
  );
}
