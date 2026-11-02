import { CheckCircle2Icon, Loader2Icon, ShieldAlertIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { scanStatusLabels } from "@/features/skills/schemas/skills.schema";
import type { ScanStatus } from "@/features/skills/types/skills.types";

const variants = {
  pending: "outline",
  passed: "success",
  flagged: "destructive",
} as const satisfies Record<ScanStatus, "outline" | "success" | "destructive">;

export function ScanStatusBadge({ status }: { status: ScanStatus }) {
  return (
    <Badge variant={variants[status]}>
      {status === "pending" ? (
        <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
      ) : null}
      {status === "passed" ? <CheckCircle2Icon aria-hidden="true" /> : null}
      {status === "flagged" ? <ShieldAlertIcon aria-hidden="true" /> : null}
      {scanStatusLabels[status]}
    </Badge>
  );
}
