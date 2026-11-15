import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";
import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";
import { Wide } from "@/features/marketing/components/chapter-heading";

function CountdownLeader() {
  return (
    <div
      aria-hidden="true"
      className="relative grid aspect-square w-56 shrink-0 place-items-center rounded-full border-2 border-brand-foreground sm:w-72"
    >
      <span className="absolute inset-3 rounded-full border border-brand-foreground/50" />
      <span className="absolute inset-x-0 top-1/2 h-px bg-brand-foreground/50" />
      <span className="absolute inset-y-0 left-1/2 w-px bg-brand-foreground/50" />
      <span className="leader-sweep absolute inset-0">
        <span className="absolute top-0 left-1/2 h-1/2 w-0.5 -translate-x-1/2 bg-brand-foreground" />
      </span>
      <BrandMarkIcon className="relative size-20 sm:size-24" />
    </div>
  );
}

export function FinalCta() {
  return (
    <section
      id="start"
      aria-labelledby="cta-title"
      className="chapter-8 panel-ember grain overflow-hidden py-20 text-brand-foreground sm:py-32"
    >
      <div className="mx-auto flex w-full max-w-7xl flex-col gap-10 px-4 sm:px-6">
        <p className="type-wide flex items-center gap-3 text-xs sm:text-sm">
          <BrandMarkIcon className="size-3.5" />
          Your next explainer
          <span aria-hidden="true" className="h-px flex-1 bg-brand-foreground/30" />
        </p>
        <div className="flex flex-col gap-10 lg:flex-row lg:items-center lg:justify-between lg:gap-16">
          <h2
            id="cta-title"
            className="type-poster text-[clamp(2.75rem,6.6vw,6.25rem)] text-balance"
          >
            The all-in-one studio for <Wide>modern explainer videos</Wide>
          </h2>
          <CountdownLeader />
        </div>
        <div className="flex flex-col gap-8 border-t border-brand-foreground/30 pt-8 lg:flex-row lg:items-center lg:justify-between">
          <p className="max-w-xl text-lg text-brand-foreground/85">
            Pay only for what you generate with credits, or subscribe for a monthly allowance.
            Prices are shown in INR at checkout.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link
              href={publicAuthLinks.getStarted.href}
              prefetch={false}
              className={buttonVariants({ variant: "ink", size: "pill-lg" })}
            >
              Start creating
              <ArrowRightIcon aria-hidden="true" />
            </Link>
            <Link
              href="/pricing"
              className={buttonVariants({ variant: "ink-outline", size: "pill-lg" })}
            >
              See pricing
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}
