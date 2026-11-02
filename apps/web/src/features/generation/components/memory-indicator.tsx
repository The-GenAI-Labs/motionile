"use client";

import { BrainIcon } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import { useMemories, useMemorySummary } from "@/features/memory/hooks/use-memories";
import { memoryKindLabels } from "@/features/memory/schemas/memory.schema";
import { flattenCursorPages } from "@/lib/api/pagination";

function MemoryPeek({ total }: { total: number }) {
  const memories = useMemories({ status: "active" });
  const items = flattenCursorPages(memories.data?.pages);
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-medium">Memories Motionile can use</h3>
      {memories.isPending ? (
        <Skeleton role="status" aria-label="Loading memories" className="h-16" />
      ) : null}
      {memories.isError ? (
        <p role="alert" className="text-sm text-destructive">
          Your memories could not be loaded.
        </p>
      ) : null}
      {memories.isSuccess && items.length === 0 ? (
        <p className="text-sm text-subtle-foreground">You have no active memories yet.</p>
      ) : null}
      {items.length > 0 ? (
        <ul aria-label="Active memories" className="max-h-60 space-y-2 overflow-y-auto">
          {items.map((memory) => (
            <li key={memory.id} className="space-y-0.5 text-sm">
              <span className="text-xs text-muted-foreground">{memoryKindLabels[memory.kind]}</span>
              <p>{memory.content}</p>
            </li>
          ))}
        </ul>
      ) : null}
      {total > items.length ? (
        <p className="text-xs text-muted-foreground">{`And ${String(total - items.length)} more.`}</p>
      ) : null}
      <p className="text-xs text-muted-foreground">
        Only the memories that fit this video are used.{" "}
        <Link href="/settings/memory" className="underline underline-offset-4">
          Manage memories
        </Link>
      </p>
    </div>
  );
}

export function MemoryIndicator() {
  const summary = useMemorySummary();
  if (summary.isPending) {
    return <Skeleton role="status" aria-label="Loading memory status" className="h-12 w-full" />;
  }
  if (summary.isError) {
    return null;
  }
  if (!summary.data.memoryEnabled) {
    return (
      <section
        aria-label="Memory"
        className="flex items-start gap-3 rounded-xl border bg-surface p-4 text-sm"
      >
        <BrainIcon aria-hidden="true" className="mt-0.5 size-4 text-muted-foreground" />
        <p className="text-subtle-foreground">
          Memory is off, so Motionile does not use what it knows about you.{" "}
          <Link href="/settings/memory" className="underline underline-offset-4">
            Turn it on
          </Link>
        </p>
      </section>
    );
  }
  const active = summary.data.counts.active;
  return (
    <section
      aria-label="Memory"
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-surface p-4 text-sm"
    >
      <div className="flex items-start gap-3">
        <BrainIcon aria-hidden="true" className="mt-0.5 size-4 text-muted-foreground" />
        <div>
          <p className="font-medium">Using your memories</p>
          <p className="text-xs text-muted-foreground">
            {active === 1 ? "1 active memory" : `${String(active)} active memories`}
          </p>
        </div>
      </div>
      <Popover>
        <PopoverTrigger asChild>
          <Button type="button" variant="outline" size="sm">
            Peek at memories
          </Button>
        </PopoverTrigger>
        <PopoverContent aria-label="Your memories">
          <MemoryPeek total={active} />
        </PopoverContent>
      </Popover>
    </section>
  );
}
