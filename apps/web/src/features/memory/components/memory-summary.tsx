"use client";

import { Skeleton } from "@/components/ui/skeleton";
import { memoryErrorMessage } from "@/features/memory/errors";
import { useMemorySummary } from "@/features/memory/hooks/use-memories";

export function MemorySummary() {
  const summary = useMemorySummary();
  if (summary.isPending) {
    return <Skeleton role="status" aria-label="Loading memory summary" className="h-20" />;
  }
  if (summary.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {memoryErrorMessage(summary.error)}
      </p>
    );
  }
  const { counts, maxPerUser } = summary.data;
  const kept = counts.active + counts.proposed;
  const items = [
    { label: "Active", value: counts.active },
    { label: "Waiting for approval", value: counts.proposed },
    { label: "Rejected", value: counts.rejected },
  ];
  return (
    <section aria-label="Memory summary" className="space-y-2">
      <dl className="grid gap-3 sm:grid-cols-3">
        {items.map((item) => (
          <div key={item.label} className="rounded-xl border bg-surface p-4">
            <dt className="text-sm text-subtle-foreground">{item.label}</dt>
            <dd className="font-mono text-2xl font-semibold">{item.value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-muted-foreground">
        {`You are using ${String(kept)} of ${String(maxPerUser)} memories. Rejected ones do not count.`}
      </p>
    </section>
  );
}
