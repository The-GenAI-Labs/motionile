import type {
  MessageFilters,
  SuppressionFilters,
} from "@/features/admin-support/types/admin-support.types";

export const adminSupportKeys = {
  all: ["admin-support"] as const,
  messages: () => [...adminSupportKeys.all, "messages"] as const,
  messageList: (filters: MessageFilters) =>
    [...adminSupportKeys.messages(), "list", filters] as const,
  message: (messageId: string) => [...adminSupportKeys.messages(), "detail", messageId] as const,
  suppressions: () => [...adminSupportKeys.all, "suppressions"] as const,
  suppressionList: (filters: SuppressionFilters) =>
    [...adminSupportKeys.suppressions(), filters] as const,
};
