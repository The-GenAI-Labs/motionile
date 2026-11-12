import { useId } from "react";

import { type BillingInterval, INTERVAL_ORDER } from "@/features/billing/plan-groups";
import { cn } from "@/lib/utils/cn";

const labels: Readonly<Record<BillingInterval, string>> = {
  month: "Monthly",
  year: "Yearly",
};

interface IntervalToggleProps {
  value: BillingInterval;
  onChange: (value: BillingInterval) => void;
  intervals?: readonly BillingInterval[];
  appearance?: "segmented" | "pill";
}

export function IntervalToggle({
  value,
  onChange,
  intervals = INTERVAL_ORDER,
  appearance = "segmented",
}: IntervalToggleProps) {
  const name = useId();
  const pill = appearance === "pill";
  return (
    <fieldset>
      <legend className="sr-only">Billing period</legend>
      <div
        className={
          pill
            ? "inline-flex rounded-full border border-foreground/10 bg-surface/60 p-1 backdrop-blur"
            : "inline-flex rounded-lg border bg-surface p-1"
        }
      >
        {intervals.map((interval) => (
          <label key={interval} className="relative cursor-pointer">
            <input
              type="radio"
              name={name}
              value={interval}
              checked={value === interval}
              onChange={() => {
                onChange(interval);
              }}
              className="peer sr-only"
            />
            <span
              className={cn(
                "block w-24 px-3 py-1.5 text-center text-sm font-medium text-muted-foreground transition-colors",
                "peer-checked:bg-elevated peer-checked:text-foreground peer-focus-visible:ring-[3px] peer-focus-visible:ring-ring",
                pill
                  ? "rounded-full peer-checked:bg-brand peer-checked:text-brand-foreground"
                  : "rounded-md",
              )}
            >
              {labels[interval]}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
