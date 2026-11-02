import { ScanStatusBadge } from "@/features/skills/components/scan-status-badge";
import {
  reasonSourceLabel,
  reasonText,
  scanStatusGuidance,
} from "@/features/skills/schemas/skills.schema";
import type { ScanReason, ScanStatus } from "@/features/skills/types/skills.types";
import { formatDateTime } from "@/lib/utils/format";

interface ScanReportProps {
  status: ScanStatus;
  reasons: readonly ScanReason[];
  warnings: readonly ScanReason[];
  scannedAt: string | null;
  overridden: boolean;
  overrideReason?: string | null;
}

function ReasonList({ reasons, label }: { reasons: readonly ScanReason[]; label: string }) {
  if (reasons.length === 0) {
    return null;
  }
  return (
    <section aria-label={label} className="space-y-2">
      <h3 className="text-sm font-medium">{label}</h3>
      <ul className="space-y-1.5 text-sm">
        {reasons.map((reason, index) => (
          <li
            key={`${reason.code}-${reason.path ?? ""}-${String(index)}`}
            className="flex flex-col gap-0.5 rounded-md border bg-surface px-3 py-2"
          >
            <span className="text-subtle-foreground">{reasonText(reason)}</span>
            <span className="font-mono text-xs text-muted-foreground">
              {reasonSourceLabel(reason.source)} · {reason.code}
              {reason.path ? ` · ${reason.path}` : ""}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ScanReport({
  status,
  reasons,
  warnings,
  scannedAt,
  overridden,
  overrideReason,
}: ScanReportProps) {
  return (
    <section aria-label="Scan result" className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <ScanStatusBadge status={status} />
        {scannedAt === null ? null : (
          <span className="text-sm text-muted-foreground">Scanned {formatDateTime(scannedAt)}</span>
        )}
      </div>
      <p role="status" className="text-sm text-subtle-foreground">
        {scanStatusGuidance[status]}
      </p>
      {overridden ? (
        <p className="rounded-md border bg-surface px-3 py-2 text-sm">
          An administrator reviewed this version and released it.
          {overrideReason ? ` Reason: ${overrideReason}` : ""}
        </p>
      ) : null}
      {status === "flagged" ? <ReasonList reasons={reasons} label="Why it was flagged" /> : null}
      <ReasonList reasons={warnings} label="Scan notes" />
    </section>
  );
}
