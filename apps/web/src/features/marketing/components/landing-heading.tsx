import type { ReactNode } from "react";

interface SerifProps {
  children: ReactNode;
}

export function Serif({ children }: SerifProps) {
  return (
    <span className="font-display text-[1.1em] leading-none font-normal tracking-[-0.02em] italic">
      {children}
    </span>
  );
}

interface LandingHeadingProps {
  id: string;
  label: string;
  title: ReactNode;
  description: ReactNode;
  action?: ReactNode;
}

export function LandingHeading({ id, label, title, description, action }: LandingHeadingProps) {
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,23rem)] lg:items-end lg:gap-16">
      <div className="flex flex-col gap-5">
        <p className="flex items-center gap-2.5 text-sm font-medium text-brand">
          <span aria-hidden="true" className="h-px w-8 bg-brand" />
          {label}
        </p>
        <h2
          id={id}
          className="max-w-4xl text-[clamp(2.25rem,4.7vw,4.25rem)] leading-[1.02] font-medium tracking-[-0.04em] text-balance"
        >
          {title}
        </h2>
      </div>
      <div className="flex flex-col items-start gap-6 lg:pb-2">
        <p className="text-base text-pretty text-subtle-foreground sm:text-lg">{description}</p>
        {action}
      </div>
    </div>
  );
}
