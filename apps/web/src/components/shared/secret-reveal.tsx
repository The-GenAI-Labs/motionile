"use client";

import { CopyIcon, TriangleAlertIcon } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { copyText } from "@/features/share-kit/clipboard";

interface SecretRevealProps {
  label: string;
  value: string;
  warning: string;
}

export function SecretReveal({ label, value, warning }: SecretRevealProps) {
  const inputId = useId();
  const [copied, setCopied] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <div className="space-y-3">
      <div
        role="note"
        aria-label="Shown once"
        className="flex gap-3 rounded-lg border border-destructive/60 bg-destructive/10 p-3 text-sm"
      >
        <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-destructive" />
        <p>{warning}</p>
      </div>
      <div className="space-y-1">
        <Label htmlFor={inputId}>{label}</Label>
        <div className="flex gap-2">
          <Input
            id={inputId}
            readOnly
            value={value}
            spellCheck={false}
            autoComplete="off"
            className="font-mono text-xs"
            onFocus={(event) => {
              event.currentTarget.select();
            }}
          />
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              void copyText(value).then((ok) => {
                setCopied(ok ? "copied" : "failed");
              });
            }}
          >
            <CopyIcon aria-hidden="true" /> Copy
          </Button>
        </div>
      </div>
      <p role="status" className="text-sm text-muted-foreground">
        {copied === "copied" ? "Copied to the clipboard." : null}
        {copied === "failed"
          ? "Copying did not work in this browser. Select the text and copy it by hand."
          : null}
      </p>
    </div>
  );
}
