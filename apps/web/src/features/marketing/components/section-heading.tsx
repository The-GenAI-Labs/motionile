import type { ReactNode } from "react";

interface EyebrowProps {
  children: ReactNode;
}

export function Eyebrow({ children }: EyebrowProps) {
  return (
    <p className="inline-flex items-center gap-2 rounded-full border border-brand/30 bg-brand/10 px-3 py-1 font-mono text-[0.6875rem] tracking-[0.2em] text-brand uppercase">
      <span aria-hidden="true" className="size-1.5 rounded-full bg-brand" />
      {children}
    </p>
  );
}

interface SectionHeadingProps {
  id: string;
  eyebrow: string;
  title: ReactNode;
  description?: ReactNode;
  align?: "center" | "start";
}

export function SectionHeading({
  id,
  eyebrow,
  title,
  description,
  align = "center",
}: SectionHeadingProps) {
  const centered = align === "center";
  return (
    <div
      className={
        centered
          ? "scroll-reveal mx-auto flex max-w-3xl flex-col items-center gap-5 text-center"
          : "scroll-reveal flex max-w-3xl flex-col items-start gap-5"
      }
    >
      <Eyebrow>{eyebrow}</Eyebrow>
      <h2
        id={id}
        className="text-3xl font-semibold tracking-tight text-balance sm:text-5xl sm:leading-[1.05]"
      >
        {title}
      </h2>
      {description ? (
        <p className="max-w-2xl text-base text-pretty text-subtle-foreground sm:text-lg">
          {description}
        </p>
      ) : null}
    </div>
  );
}

interface AccentProps {
  children: ReactNode;
}

export function Accent({ children }: AccentProps) {
  return (
    <span className="bg-gradient-to-r from-brand via-brand-strong to-brand bg-clip-text text-transparent">
      {children}
    </span>
  );
}
