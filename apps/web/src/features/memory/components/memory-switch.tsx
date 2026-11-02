"use client";

import { useState } from "react";
import { toast } from "sonner";

import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { memoryErrorMessage } from "@/features/memory/errors";
import { useMemoryEnabled } from "@/features/memory/hooks/use-memory-enabled";

export function MemorySwitch() {
  const memory = useMemoryEnabled();
  const [failure, setFailure] = useState<unknown>(null);
  const change = async (next: boolean) => {
    setFailure(null);
    try {
      await memory.setMemoryEnabled(next);
      toast.success(next ? "Memory is on" : "Memory is off");
    } catch (error) {
      setFailure(error);
    }
  };
  return (
    <section
      aria-labelledby="memory-switch-heading"
      className="space-y-3 rounded-xl border bg-surface p-5"
    >
      <h2 id="memory-switch-heading" className="text-lg font-semibold">
        Memory
      </h2>
      <div className="flex items-start justify-between gap-6">
        <div className="space-y-1">
          <Label htmlFor="memory-enabled">Use memory in my videos</Label>
          <p id="memory-enabled-description" className="max-w-xl text-sm text-subtle-foreground">
            When on, Motionile recalls your active memories while it plans and writes a video, and
            suggests new ones after a video finishes. When off, nothing is recalled or suggested.
            You can still manage your memories below.
          </p>
        </div>
        <Switch
          id="memory-enabled"
          aria-describedby="memory-enabled-description"
          checked={memory.memoryEnabled ?? false}
          disabled={!memory.isReady || memory.isUpdating}
          onCheckedChange={(next) => {
            void change(next);
          }}
        />
      </div>
      <p className="text-sm text-muted-foreground">
        Only memories you approve are ever used. A suggestion stays in your inbox until you approve
        it, and rejected ones are never used.
      </p>
      {memory.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {memoryErrorMessage(memory.error)}
        </p>
      ) : null}
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {memoryErrorMessage(failure)}
        </p>
      )}
    </section>
  );
}
