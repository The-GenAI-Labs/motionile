import type { ReactNode } from "react";

import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";

type Surface = "ink" | "cobalt" | "ember";

const labelClassNames: Record<Surface, string> = {
  ink: "text-brand",
  cobalt: "text-foreground",
  ember: "text-brand-foreground",
};

const ruleClassNames: Record<Surface, string> = {
  ink: "bg-foreground/15",
  cobalt: "bg-foreground/25",
  ember: "bg-brand-foreground/30",
};

const descriptionClassNames: Record<Surface, string> = {
  ink: "text-subtle-foreground",
  cobalt: "text-foreground/85",
  ember: "text-brand-foreground/85",
};

interface WideProps {
  children: ReactNode;
}

export function Wide({ children }: WideProps) {
  return (
    <span className="type-wide text-[0.56em] leading-[0] font-medium tracking-[-0.03em] normal-case sm:whitespace-nowrap">
      {children}
    </span>
  );
}

interface ChapterHeadingProps {
  id: string;
  label: string;
  title: ReactNode;
  description: ReactNode;
  action?: ReactNode;
  surface?: Surface;
}

export function ChapterHeading({
  id,
  label,
  title,
  description,
  action,
  surface = "ink",
}: ChapterHeadingProps) {
  return (
    <div className="flex flex-col gap-7">
      <p
        className={`type-wide flex items-center gap-3 text-xs sm:text-sm ${labelClassNames[surface]}`}
      >
        <BrandMarkIcon className="size-3.5" />
        {label}
        <span aria-hidden="true" className={`h-px flex-1 ${ruleClassNames[surface]}`} />
      </p>
      <h2 id={id} className="type-poster max-w-6xl text-[clamp(2.5rem,6vw,5.5rem)] text-balance">
        {title}
      </h2>
      <div className="flex flex-col items-start gap-6 sm:flex-row sm:items-center sm:justify-between">
        <p
          className={`max-w-xl text-base text-pretty sm:text-lg ${descriptionClassNames[surface]}`}
        >
          {description}
        </p>
        {action}
      </div>
    </div>
  );
}
