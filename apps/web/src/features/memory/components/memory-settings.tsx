"use client";

import { MemoryInbox } from "@/features/memory/components/memory-inbox";
import { MemoryList } from "@/features/memory/components/memory-list";
import { MemorySummary } from "@/features/memory/components/memory-summary";
import { MemorySwitch } from "@/features/memory/components/memory-switch";
import { useMemorySummary } from "@/features/memory/hooks/use-memories";
import { effectiveMaxLength } from "@/features/memory/schemas/memory.schema";

export function MemorySettings() {
  const summary = useMemorySummary();
  const maxLength = effectiveMaxLength(summary.data?.maxLength);
  return (
    <div className="space-y-10">
      <MemorySwitch />
      <MemorySummary />
      <MemoryInbox maxLength={maxLength} />
      <MemoryList maxLength={maxLength} />
    </div>
  );
}
