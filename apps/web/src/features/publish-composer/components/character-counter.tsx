import type { CountingMethod } from "@/features/publish-composer/counting";
import { cn } from "@/lib/utils/cn";

const units: Readonly<Record<CountingMethod, string>> = {
  characters: "characters",
  graphemes: "characters",
  utf16: "characters",
  bytes: "bytes",
  x_weighted: "weighted characters",
};

export const countingHints: Readonly<Record<CountingMethod, string | null>> = {
  characters: null,
  graphemes: null,
  utf16: "Emoji count as 2.",
  bytes: "Counted in bytes: accents and emoji use more than one byte each.",
  x_weighted:
    "Links count as 23 characters. Emoji and most non-Latin characters count as 2. Hashtags count too.",
};

interface CharacterCounterProps {
  id: string;
  used: number;
  limit: number;
  method: CountingMethod;
}

export function CharacterCounter({ id, used, limit, method }: CharacterCounterProps) {
  const over = used > limit;
  return (
    <div className="flex flex-wrap items-center gap-x-2 text-xs">
      <p id={id} className={cn("font-mono", over ? "text-destructive" : "text-muted-foreground")}>
        {`${String(used)} / ${String(limit)} ${units[method]}`}
        {over ? `, ${String(used - limit)} over` : ""}
      </p>
      <span role="status" className="sr-only">
        {over ? "Over the limit" : ""}
      </span>
    </div>
  );
}
