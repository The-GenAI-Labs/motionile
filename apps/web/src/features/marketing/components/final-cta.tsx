import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";

export function FinalCta() {
  return (
    <section id="start" aria-labelledby="cta-title" className="chapter-8 px-3 pb-3 sm:px-4 sm:pb-4">
      <div className="overflow-hidden rounded-[2.5rem] bg-tint-lime px-5 py-20 sm:px-10 sm:py-28">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-10">
          <p className="flex items-center gap-2.5 text-sm font-medium">
            <span aria-hidden="true" className="size-2 rounded-full bg-foreground" />
            Your next explainer
          </p>
          <h2
            id="cta-title"
            className="type-display max-w-6xl text-[clamp(3rem,9vw,8.5rem)] text-balance"
          >
            The all-in-one studio for modern explainer videos
          </h2>
          <div className="flex flex-col gap-8 border-t border-foreground/20 pt-8 lg:flex-row lg:items-center lg:justify-between">
            <p className="max-w-xl text-lg text-foreground/80">
              Pay only for what you generate with credits, or subscribe for a monthly allowance.
              Prices are shown in INR at checkout.
            </p>
            <div className="flex flex-wrap gap-3">
              <Link
                href={publicAuthLinks.getStarted.href}
                prefetch={false}
                className={buttonVariants({ size: "pill-lg" })}
              >
                Start creating
                <ArrowRightIcon aria-hidden="true" />
              </Link>
              <Link
                href="/pricing"
                className={buttonVariants({
                  variant: "ghost",
                  size: "pill-lg",
                  className: "border border-foreground/30",
                })}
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
