import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";
import { Serif } from "@/features/marketing/components/landing-heading";

export function FinalCta() {
  return (
    <section aria-labelledby="cta-title" className="px-2 pb-2 sm:px-3 sm:pb-3">
      <div className="panel-ember grain overflow-hidden rounded-[2rem] px-5 py-20 text-brand-foreground sm:rounded-[2.75rem] sm:px-10 sm:py-32">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-10">
          <p className="flex items-center gap-2.5 text-sm font-medium">
            <span aria-hidden="true" className="h-px w-8 bg-brand-foreground" />
            Your next explainer
          </p>
          <h2
            id="cta-title"
            className="max-w-5xl text-[clamp(2.5rem,7vw,6.25rem)] leading-[0.96] font-medium tracking-[-0.05em] text-balance"
          >
            The all-in-one studio for <Serif>modern explainer videos</Serif>
          </h2>
          <div className="flex flex-col gap-8 lg:flex-row lg:items-end lg:justify-between">
            <p className="max-w-xl text-lg text-brand-foreground/85 sm:text-xl">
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
      </div>
    </section>
  );
}
