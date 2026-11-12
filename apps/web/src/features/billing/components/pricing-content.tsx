import { PlusIcon } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { EmptyState } from "@/components/shared/empty-state";
import { siteConfig } from "@/config/site";
import { PricingPacks } from "@/features/billing/components/pricing-packs";
import { PricingPlans } from "@/features/billing/components/pricing-plans";
import type { Products } from "@/features/billing/types/billing.types";
import { ChannelMarquee } from "@/features/marketing/components/channel-marquee";
import { Accent, Eyebrow, SectionHeading } from "@/features/marketing/components/section-heading";
import { buildProductJsonLd, JsonLd } from "@/lib/seo/json-ld";

interface PricingContentProps {
  products: Products | null;
}

interface FaqEntry {
  question: string;
  answer: ReactNode;
}

const linkClass =
  "rounded-sm text-foreground underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

const creditFacts = [
  {
    term: "What is a credit?",
    description:
      "A credit is the unit Motionile uses to pay for the work behind a video: planning, narration, animation, rendering and publishing.",
  },
  {
    term: "When are credits spent?",
    description:
      "Credits are spent when a video is generated. You see the credit cost before you approve a storyboard.",
  },
  {
    term: "Do credits expire?",
    description:
      "Subscription credits expire at the end of each billing period. Credits from credit packs never expire.",
  },
  {
    term: "What if a generation fails?",
    description:
      "Credits are held when a generation starts, charged only for work that completes, and anything left over returns to your wallet straight away.",
  },
] as const;

const faqEntries: readonly FaqEntry[] = [
  {
    question: "How does billing work?",
    answer:
      "Subscriptions renew automatically at the end of each billing period and credit packs are one-time payments. Payments are processed securely by Razorpay in Indian Rupees, and you get a payment receipt by email. GST tax invoices are not issued yet.",
  },
  {
    question: "Can I cancel my subscription?",
    answer:
      "Yes, at any time from your billing settings. Cancellation takes effect at the end of the current billing period, so you keep your plan and its credits until then and are not charged again.",
  },
  {
    question: "Can I change my plan?",
    answer:
      "Yes. A plan change applies from your next billing cycle, so nothing changes mid-period and you keep the credits you already have.",
  },
  {
    question: "Can I get a refund?",
    answer: (
      <>
        Refunds follow our{" "}
        <Link href="/legal/refund-policy" className={linkClass}>
          refund and cancellation policy
        </Link>
        . If a payment succeeded but credits did not arrive, contact{" "}
        {siteConfig.contact.billingEmail}.
      </>
    ),
  },
  {
    question: "Are prices inclusive of GST?",
    answer:
      "Yes. Every price on this page includes GST and is shown as incl. GST. The amount you see is exactly the amount you pay at checkout.",
  },
];

export function PricingContent({ products }: PricingContentProps) {
  return (
    <div className="relative -mt-16 overflow-hidden pt-16 pb-24">
      <div
        aria-hidden="true"
        className="bg-grid-lines absolute inset-x-0 top-0 h-[40rem] [mask-image:radial-gradient(ellipse_at_top,black_15%,transparent_70%)]"
      />
      <div
        aria-hidden="true"
        className="glow-pulse absolute -top-40 left-1/2 h-96 w-[56rem] max-w-[150vw] -translate-x-1/2 rounded-full bg-brand/25 blur-[130px]"
      />
      <header className="relative mx-auto flex w-full max-w-3xl flex-col items-center px-4 pt-20 pb-12 text-center sm:px-6 sm:pt-24">
        <Eyebrow>Pricing</Eyebrow>
        <h1 className="mt-6 text-5xl font-semibold tracking-tighter text-balance sm:text-7xl">
          Plans and <Accent>pricing</Accent>
        </h1>
        <p className="mt-5 max-w-2xl text-base text-pretty text-subtle-foreground sm:text-lg">
          {siteConfig.name} runs on credits. Choose a subscription for credits that renew every
          billing period, or buy a credit pack once and use it whenever you like. All prices include
          GST.
        </p>
      </header>
      <div className="relative flex flex-col gap-24 px-4 sm:px-6">
        {products === null ? (
          <div className="mx-auto w-full max-w-3xl">
            <EmptyState
              title="Pricing is temporarily unavailable"
              description="We could not load plans and credit packs right now. Please check back in a few minutes."
            />
          </div>
        ) : (
          <>
            <section aria-labelledby="plans-title">
              <h2 id="plans-title" className="sr-only">
                Subscription plans
              </h2>
              <PricingPlans subscriptions={products.subscriptions} />
              <p className="mt-8 text-center text-sm text-muted-foreground">
                Creating an account is free. Cancel a subscription any time from your billing
                settings.
              </p>
            </section>
            <section aria-labelledby="packs-title" className="flex flex-col gap-10">
              <SectionHeading
                id="packs-title"
                eyebrow="Pay as you go"
                title="Credit packs"
                description="Buy credits once and use them whenever you like. Credits from packs never expire."
              />
              <PricingPacks packs={products.creditPacks} />
            </section>
            <JsonLd
              data={[...products.creditPacks, ...products.subscriptions].map((product) =>
                buildProductJsonLd({ ...product, path: "/pricing" }),
              )}
            />
          </>
        )}
      </div>
      <div className="relative mt-24">
        <ChannelMarquee title="Every plan publishes to the channels your audience uses" />
      </div>
      <div className="relative mx-auto mt-24 flex w-full max-w-6xl flex-col gap-24 px-4 sm:px-6">
        <section aria-labelledby="credits-title" className="flex flex-col gap-10">
          <SectionHeading
            id="credits-title"
            eyebrow="Credits"
            title="How credits work"
            description="One simple unit pays for the planning, narration, animation, rendering and publishing behind a video."
          />
          <dl className="grid gap-4 sm:grid-cols-2">
            {creditFacts.map((fact) => (
              <div
                key={fact.term}
                className="scroll-reveal rounded-2xl border border-foreground/10 bg-surface/50 p-6 transition-colors hover:border-brand/40"
              >
                <dt className="font-medium">{fact.term}</dt>
                <dd className="mt-2 text-sm text-subtle-foreground">{fact.description}</dd>
              </div>
            ))}
          </dl>
        </section>
        <section
          aria-labelledby="faq-title"
          className="mx-auto flex w-full max-w-3xl flex-col gap-10"
        >
          <SectionHeading id="faq-title" eyebrow="FAQ" title="Billing questions" />
          <div className="flex flex-col gap-3">
            {faqEntries.map((entry) => (
              <details
                key={entry.question}
                className="group scroll-reveal rounded-2xl border border-foreground/10 bg-surface/50 p-5 open:border-brand/40"
              >
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 rounded-sm font-medium focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none [&::-webkit-details-marker]:hidden">
                  {entry.question}
                  <PlusIcon
                    aria-hidden="true"
                    className="size-4 shrink-0 text-brand transition-transform duration-300 group-open:rotate-45"
                  />
                </summary>
                <div className="mt-3 text-sm text-subtle-foreground">{entry.answer}</div>
              </details>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
