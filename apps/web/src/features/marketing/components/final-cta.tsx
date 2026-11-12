import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";
import { Accent, Eyebrow } from "@/features/marketing/components/section-heading";

export function FinalCta() {
  return (
    <section aria-labelledby="cta-title" className="px-4 pb-24 sm:px-6 sm:pb-32">
      <div className="scroll-reveal relative mx-auto w-full max-w-7xl overflow-hidden rounded-3xl border border-brand/30 bg-surface px-6 py-20 text-center sm:px-12 sm:py-28">
        <div
          aria-hidden="true"
          className="bg-grid-lines absolute inset-0 [mask-image:radial-gradient(ellipse_at_center,black,transparent_70%)]"
        />
        <div
          aria-hidden="true"
          className="glow-pulse absolute -bottom-40 left-1/2 h-96 w-[52rem] max-w-[160vw] -translate-x-1/2 rounded-full bg-brand/35 blur-[120px]"
        />
        <div className="relative flex flex-col items-center gap-6">
          <Eyebrow>Your next explainer</Eyebrow>
          <h2
            id="cta-title"
            className="max-w-4xl text-4xl font-semibold tracking-tighter text-balance sm:text-6xl"
          >
            The all-in-one studio for <Accent>modern explainer videos</Accent>
          </h2>
          <p className="max-w-2xl text-lg text-subtle-foreground">
            Pay only for what you generate with credits, or subscribe for a monthly allowance.
            Prices are shown in INR at checkout.
          </p>
          <div className="mt-2 flex flex-wrap justify-center gap-3">
            <Link
              href={publicAuthLinks.getStarted.href}
              prefetch={false}
              className={buttonVariants({ variant: "brand", size: "pill" })}
            >
              Start creating
              <ArrowRightIcon aria-hidden="true" />
            </Link>
            <Link href="/pricing" className={buttonVariants({ variant: "glass", size: "pill" })}>
              See pricing
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}
