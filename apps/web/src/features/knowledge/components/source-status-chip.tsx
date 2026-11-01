import { AlertCircleIcon, CheckCircle2Icon, Loader2Icon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { sourceStatusLabels } from "@/features/knowledge/schemas/knowledge.schema";
import type { SourceStatus } from "@/features/knowledge/types/knowledge.types";

export function SourceStatusChip({ status }: { status: SourceStatus }) {
  if (status === "ready") {
    return (
      <Badge variant="success">
        <CheckCircle2Icon aria-hidden="true" /> {sourceStatusLabels[status]}
      </Badge>
    );
  }
  if (status === "failed") {
    return (
      <Badge variant="destructive">
        <AlertCircleIcon aria-hidden="true" /> {sourceStatusLabels[status]}
      </Badge>
    );
  }
  return (
    <Badge variant="outline">
      <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />{" "}
      {sourceStatusLabels[status]}
    </Badge>
  );
}
