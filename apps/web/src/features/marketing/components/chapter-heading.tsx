import type { ReactNode } from "react";

interface MarkProps {
  children: ReactNode;
  tone?: string;
}

export function Mark({ children, tone = "" }: MarkProps) {
  return <span className={`mark ${tone}`}>{children}</span>;
}

interface ChapterHeadingProps {
  id: string;
  label: string;
  title: ReactNode;
  description: ReactNode;
  action?: ReactNode;
}

export function ChapterHeading({ id, label, title, description, action }: ChapterHeadingProps) {
  return (
    <div className="flex flex-col gap-6">
      <p className="flex items-center gap-2.5 text-sm font-medium text-subtle-foreground">
        <span aria-hidden="true" className="size-2 rounded-full bg-hot" />
        {label}
      </p>
      <h2
        id={id}
        className="type-display max-w-5xl text-[clamp(2.5rem,5.8vw,5.25rem)] text-balance"
      >
        {title}
      </h2>
      <div className="flex flex-col items-start gap-6 sm:flex-row sm:items-end sm:justify-between">
        <p className="max-w-xl text-lg text-pretty text-subtle-foreground">{description}</p>
        {action}
      </div>
    </div>
  );
}
