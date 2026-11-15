import { CheckIcon } from "lucide-react";

import { platformList } from "@/features/publishing/platforms";
import { headlineDisplay } from "@/lib/fonts/headline";

const queueDelays = [
  "[--queue-delay:0s]",
  "[--queue-delay:0.35s]",
  "[--queue-delay:0.7s]",
  "[--queue-delay:1.05s]",
  "[--queue-delay:1.4s]",
  "[--queue-delay:1.75s]",
  "[--queue-delay:2.1s]",
  "[--queue-delay:2.45s]",
  "[--queue-delay:2.8s]",
  "[--queue-delay:3.15s]",
  "[--queue-delay:3.5s]",
  "[--queue-delay:3.85s]",
] as const;

interface ChannelBoardProps {
  title: string;
  className?: string;
}

export function ChannelBoard({ title, className = "" }: ChannelBoardProps) {
  return (
    <section
      id="channels"
      aria-labelledby="channels-title"
      className={`py-20 sm:py-28 ${headlineDisplay.variable} ${className}`}
    >
      <div className="mx-auto grid w-full max-w-7xl gap-10 px-4 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)] lg:gap-16">
        <h2
          id="channels-title"
          className="type-display text-[clamp(2.25rem,4.4vw,3.75rem)] text-balance"
        >
          {title}
        </h2>
        <ul className="grid grid-cols-2 overflow-hidden rounded-3xl border border-foreground/15 bg-surface sm:grid-cols-3">
          {platformList.map((platform, index) => (
            <li
              key={platform.name}
              className="-mr-px -mb-px flex items-center justify-between gap-3 border-r border-b border-foreground/15 px-4 py-5 text-base font-medium sm:px-5 sm:py-6 sm:text-lg"
            >
              {platform.name}
              <span
                aria-hidden="true"
                className={`queue-tick grid size-5 shrink-0 place-items-center rounded-full bg-tint-lime text-foreground ${queueDelays[index] ?? ""}`}
              >
                <CheckIcon className="size-3" strokeWidth={3} />
              </span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
