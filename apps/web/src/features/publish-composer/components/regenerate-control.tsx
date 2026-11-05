"use client";

import { Loader2Icon, SparklesIcon } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";
import { composerErrorMessage } from "@/features/publish-composer/errors";
import {
  instructionSchema,
  MAX_INSTRUCTION_CHARS,
} from "@/features/publish-composer/schemas/composer.schema";

const keepFocusThatMovedOn = (event: Event) => {
  const focused = document.activeElement;
  if (focused !== null && focused !== document.body) {
    event.preventDefault();
  }
};

interface RegenerateControlProps {
  triggerLabel: string;
  actionLabel: string;
  isPending: boolean;
  error: unknown;
  onGenerate: (instructions: string | null) => Promise<boolean>;
}

export function RegenerateControl({
  triggerLabel,
  actionLabel,
  isPending,
  error,
  onGenerate,
}: RegenerateControlProps) {
  const fieldId = useId();
  const [open, setOpen] = useState(false);
  const [instructions, setInstructions] = useState("");
  const tooLong = !instructionSchema.safeParse(instructions).success;

  const run = async () => {
    const trimmed = instructions.trim();
    if (await onGenerate(trimmed === "" ? null : trimmed)) {
      setOpen(false);
    }
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button type="button" variant="outline" size="sm">
          <SparklesIcon aria-hidden="true" /> {triggerLabel}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="space-y-3" onCloseAutoFocus={keepFocusThatMovedOn}>
        <div className="space-y-2">
          <Label htmlFor={fieldId}>Instructions (optional)</Label>
          <Textarea
            id={fieldId}
            value={instructions}
            rows={3}
            placeholder="For example: keep it playful and end with a question"
            aria-invalid={tooLong}
            onChange={(event) => {
              setInstructions(event.target.value);
            }}
          />
          {tooLong ? (
            <p role="alert" className="text-sm text-destructive">
              {`Use at most ${String(MAX_INSTRUCTION_CHARS)} characters.`}
            </p>
          ) : null}
        </div>
        {error === null || error === undefined ? null : (
          <p role="alert" className="text-sm text-destructive">
            {composerErrorMessage(error)}
          </p>
        )}
        <Button
          type="button"
          disabled={isPending || tooLong}
          aria-busy={isPending}
          onClick={() => {
            void run();
          }}
        >
          {isPending ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : null}
          {actionLabel}
        </Button>
      </PopoverContent>
    </Popover>
  );
}
