import { Badge } from "@/components/ui/badge";
import type { AccountStatus } from "@/features/publishing/types/publishing.types";

const statusLabels = {
  active: "Connected",
  expired: "Needs reconnecting",
  revoked: "Access revoked",
  error: "Problem found",
  disconnected: "Disconnected",
} as const satisfies Record<AccountStatus, string>;

const statusVariants = {
  active: "success",
  expired: "destructive",
  revoked: "destructive",
  error: "destructive",
  disconnected: "outline",
} as const satisfies Record<AccountStatus, "success" | "destructive" | "outline">;

export const statusGuidance = {
  active: null,
  expired: "Access has expired. Reconnect to keep publishing to this account.",
  revoked: "Access was removed on the platform. Reconnect to publish to this account again.",
  error: "Motionile could not confirm this account. Check it now or reconnect.",
  disconnected: null,
} as const satisfies Record<AccountStatus, string | null>;

export function AccountStatusBadge({ status }: { status: AccountStatus }) {
  return <Badge variant={statusVariants[status]}>{statusLabels[status]}</Badge>;
}
