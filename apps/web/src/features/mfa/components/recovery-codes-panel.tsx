"use client";

import { CopyIcon, DownloadIcon, TriangleAlertIcon } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { recoveryCodesText } from "@/features/mfa/schemas/mfa.schema";
import { copyText } from "@/features/share-kit/clipboard";
import { downloadTextFile } from "@/lib/utils/download";

const RECOVERY_CODES_FILENAME = "motionile-recovery-codes.txt";

interface RecoveryCodesPanelProps {
  codes: readonly string[];
  title: string;
  intro: string;
  onDone: () => void;
}

export function RecoveryCodesPanel({ codes, title, intro, onDone }: RecoveryCodesPanelProps) {
  const headingId = useId();
  const acknowledgementId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [saved, setSaved] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    headingRef.current?.focus();
  }, []);
  return (
    <section aria-labelledby={headingId} className="space-y-4">
      <h3
        id={headingId}
        ref={headingRef}
        tabIndex={-1}
        className="text-lg font-semibold outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
      >
        {title}
      </h3>
      <p className="text-muted-foreground">{intro}</p>
      <div
        role="note"
        className="flex gap-3 rounded-lg border border-destructive/60 bg-destructive/10 p-3 text-sm"
      >
        <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-destructive" />
        <p>
          These codes are shown only once. Each one signs you in a single time if you lose your
          authenticator. Store them somewhere safe, such as a password manager.
        </p>
      </div>
      <ol
        aria-label="Recovery codes"
        className="grid gap-2 rounded-lg border bg-background p-4 font-mono sm:grid-cols-2"
      >
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            void copyText(codes.join("\n")).then((ok) => {
              setNotice(
                ok
                  ? "Recovery codes copied to the clipboard."
                  : "Copying did not work in this browser. Select the codes and copy them by hand.",
              );
            });
          }}
        >
          <CopyIcon aria-hidden="true" /> Copy codes
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            downloadTextFile(RECOVERY_CODES_FILENAME, recoveryCodesText(codes), "text/plain");
            setNotice("Recovery codes downloaded.");
          }}
        >
          <DownloadIcon aria-hidden="true" /> Download codes
        </Button>
      </div>
      <p role="status" className="text-sm text-muted-foreground">
        {notice}
      </p>
      <div className="flex items-center gap-3">
        <Checkbox
          id={acknowledgementId}
          checked={saved}
          onCheckedChange={(checked) => {
            setSaved(checked === true);
          }}
        />
        <Label htmlFor={acknowledgementId}>I saved my recovery codes somewhere safe</Label>
      </div>
      <Button type="button" disabled={!saved} onClick={onDone}>
        Done
      </Button>
    </section>
  );
}
