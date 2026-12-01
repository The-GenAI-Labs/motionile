import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";

export function RenderCta() {
  return (
    <section id="start" aria-labelledby="cta-title" className="chapter-8 px-3 pb-3 sm:px-4 sm:pb-4">
      <div className="mx-auto flex w-full max-w-[90rem] flex-col items-center rounded-[2rem] bg-tint-lime px-6 py-20 text-center text-foreground sm:py-28">
        <p className="font-mono text-xs text-subtle-foreground">Your next explainer</p>
        <h2
          id="cta-title"
          className="type-display mt-5 max-w-4xl text-[clamp(2.5rem,5.6vw,5rem)] text-balance"
        >
          The all-in-one studio for modern explainer videos
        </h2>
        <div aria-hidden="true" className="mt-10 w-full max-w-xl text-left">
          <div className="flex justify-between font-mono text-xs text-subtle-foreground">
            <span>Rendering your_first_explainer.mp4</span>
            <span>16:9 · 9:16 · 1:1</span>
          </div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-foreground/15">
            <span className="scroll-grow-x block h-full rounded-full bg-foreground" />
          </div>
        </div>
        <p className="mt-10 max-w-xl text-lg text-pretty">
          Pay only for what you generate with credits, or subscribe for a monthly allowance. Prices
          are shown in INR at checkout.
        </p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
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
    </section>
  );
}
