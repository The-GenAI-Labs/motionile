import type { Publication } from "@/features/publishing/types/publication.types";
import { formatCredits } from "@/lib/utils/format";

interface SummaryItem {
  label: string;
  value: string;
}

const itemsOf = (publication: Publication): SummaryItem[] => {
  const { summary } = publication;
  return [
    { label: "Posts", value: formatCredits(summary.total) },
    { label: "Published", value: formatCredits(summary.published) },
    { label: "In progress", value: formatCredits(summary.inFlight) },
    { label: "Failed", value: formatCredits(summary.failed) },
    { label: "Unknown", value: formatCredits(summary.unknown) },
    { label: "Cancelled", value: formatCredits(summary.cancelled) },
    { label: "Credits reserved", value: formatCredits(summary.creditsReserved) },
    { label: "Credits charged", value: formatCredits(summary.creditsCharged) },
  ];
};

export function PublicationSummaryPanel({ publication }: { publication: Publication }) {
  return (
    <section aria-label="Summary" className="rounded-xl border bg-surface p-4">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {itemsOf(publication).map((item) => (
          <div key={item.label} className="space-y-1">
            <dt className="text-xs text-muted-foreground">{item.label}</dt>
            <dd className="font-mono text-lg">{item.value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
