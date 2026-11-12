import { TriangleAlertIcon } from "lucide-react";
import type { ReactNode } from "react";

import { siteConfig } from "@/config/site";

export interface LegalSection {
  id: string;
  title: string;
  content: ReactNode;
}

interface LegalDocumentProps {
  title: string;
  summary: string;
  sections: readonly LegalSection[];
}

export function LegalDocument({ title, summary, sections }: LegalDocumentProps) {
  return (
    <article className="relative -mt-16 pt-16">
      <div
        aria-hidden="true"
        className="bg-grid-lines absolute inset-x-0 top-0 h-96 [mask-image:radial-gradient(ellipse_at_top,black_10%,transparent_70%)]"
      />
      <div
        aria-hidden="true"
        className="absolute -top-32 left-1/2 h-72 w-[44rem] max-w-[140vw] -translate-x-1/2 rounded-full bg-brand/15 blur-[120px]"
      />
      <header className="relative mx-auto flex w-full max-w-4xl flex-col items-center px-4 pt-20 pb-12 text-center sm:px-6">
        <p className="inline-flex items-center gap-2 rounded-full border border-brand/30 bg-brand/10 px-3 py-1 font-mono text-[0.6875rem] tracking-[0.2em] text-brand uppercase">
          <span aria-hidden="true" className="size-1.5 rounded-full bg-brand" />
          Legal
        </p>
        <h1 className="mt-6 text-4xl font-semibold tracking-tighter text-balance sm:text-6xl">
          {title}
        </h1>
        <p className="mt-5 max-w-2xl text-base text-pretty text-subtle-foreground sm:text-lg">
          {summary}
        </p>
        <dl className="mt-8 flex flex-wrap justify-center gap-x-8 gap-y-2 font-mono text-xs text-muted-foreground">
          <div className="flex gap-2">
            <dt>Effective date:</dt>
            <dd className="text-subtle-foreground">{siteConfig.legal.effectiveDate}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Last updated:</dt>
            <dd className="text-subtle-foreground">{siteConfig.legal.lastUpdated}</dd>
          </div>
        </dl>
      </header>
      <div className="relative mx-auto grid w-full max-w-6xl gap-10 px-4 pb-24 sm:px-6 lg:grid-cols-[16rem_1fr]">
        <nav
          aria-label="Table of contents"
          className="h-fit rounded-2xl border border-foreground/10 bg-surface/50 p-5 lg:sticky lg:top-24"
        >
          <h2 className="font-mono text-xs tracking-[0.2em] text-subtle-foreground uppercase">
            Contents
          </h2>
          <ol className="mt-4 flex list-none flex-col gap-1 text-sm text-muted-foreground">
            {sections.map((section, index) => (
              <li key={section.id}>
                <a
                  href={`#${section.id}`}
                  className="flex gap-2 rounded-md px-2 py-1.5 transition-colors hover:bg-foreground/5 hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
                >
                  <span aria-hidden="true" className="font-mono text-xs text-brand">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  {section.title}
                </a>
              </li>
            ))}
          </ol>
        </nav>
        <div className="flex min-w-0 flex-col gap-10">
          <aside
            role="note"
            aria-label="Draft notice"
            className="flex gap-3 rounded-2xl border border-brand/40 bg-brand/10 p-4 text-sm"
          >
            <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-brand" />
            <p>
              <strong className="font-semibold">Draft: pending legal review.</strong> This document
              is a draft and has not yet been reviewed by a lawyer. Placeholders in square brackets
              will be completed before it takes effect.
            </p>
          </aside>
          {sections.map((section, index) => (
            <section
              key={section.id}
              id={section.id}
              aria-labelledby={`${section.id}-title`}
              className="scroll-mt-24 border-t border-foreground/10 pt-10 first-of-type:border-t-0 first-of-type:pt-0"
            >
              <h2 id={`${section.id}-title`} className="text-2xl font-semibold tracking-tight">
                <span aria-hidden="true" className="mr-3 font-mono text-base text-brand">
                  {String(index + 1).padStart(2, "0")}
                </span>
                {section.title}
              </h2>
              <div className="mt-5 flex flex-col gap-3 leading-relaxed text-subtle-foreground [&_a]:text-brand [&_a]:underline [&_a]:underline-offset-4 [&_a:hover]:text-brand-strong [&_li]:ml-5 [&_ol]:list-decimal [&_strong]:text-foreground [&_ul]:list-disc [&_ul]:space-y-1.5 [&_li::marker]:text-brand">
                {section.content}
              </div>
            </section>
          ))}
        </div>
      </div>
    </article>
  );
}
