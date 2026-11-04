import { Badge } from "@/components/ui/badge";
import { chipLabels, chipVariants } from "@/features/publishing/schemas/publication.schema";
import type { ChipStatus } from "@/features/publishing/types/publication.types";

export function TargetStatusChip({ status }: { status: ChipStatus }) {
  return <Badge variant={chipVariants[status]}>{chipLabels[status]}</Badge>;
}
