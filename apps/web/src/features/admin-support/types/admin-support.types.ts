import type {
  zContactMessageDetail,
  zContactMessageSummary,
  zContactStatus,
  zSuppressionCreateRequest,
  zSuppressionView,
} from "@motionile/api-contract";
import type { z } from "zod";

export type ContactMessage = z.output<typeof zContactMessageSummary>;
export type ContactMessageDetail = z.output<typeof zContactMessageDetail>;
export type ContactStatus = z.output<typeof zContactStatus>;
export type Suppression = z.output<typeof zSuppressionView>;
export type SuppressionInput = z.input<typeof zSuppressionCreateRequest>;

export interface MessageFilters {
  status?: ContactStatus;
}

export interface SuppressionFilters {
  search?: string;
}

export interface MarkMessageInput {
  messageId: string;
  status: "handled" | "spam";
}
