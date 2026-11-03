import { Badge } from "@/components/ui/badge";
import {
  publicationStatusLabels,
  publicationStatusVariants,
} from "@/features/publishing/schemas/publication.schema";
import type { PublicationStatus } from "@/features/publishing/types/publication.types";

export function PublicationStatusBadge({ status }: { status: PublicationStatus }) {
  return (
    <Badge variant={publicationStatusVariants[status]}>{publicationStatusLabels[status]}</Badge>
  );
}
