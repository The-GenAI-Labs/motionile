"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createSuppression,
  deleteSuppression,
  getMessage,
  listMessages,
  listSuppressions,
  markMessage,
} from "@/features/admin-support/api/admin-support.api";
import { adminSupportKeys } from "@/features/admin-support/query-keys";
import type {
  MarkMessageInput,
  MessageFilters,
  SuppressionFilters,
  SuppressionInput,
} from "@/features/admin-support/types/admin-support.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useMessages = (filters: MessageFilters) =>
  useCursorList(adminSupportKeys.messageList(filters), (cursor) => listMessages(filters, cursor));

export const useMessage = (messageId: string) =>
  useQuery({ queryKey: adminSupportKeys.message(messageId), queryFn: () => getMessage(messageId) });

export const useMarkMessage = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: MarkMessageInput) => markMessage(input),
    onSuccess: (message) => {
      client.setQueryData(adminSupportKeys.message(message.id), message);
      return client.invalidateQueries({ queryKey: adminSupportKeys.messages() });
    },
  });
};

export const useSuppressions = (filters: SuppressionFilters) =>
  useCursorList(adminSupportKeys.suppressionList(filters), (cursor) =>
    listSuppressions(filters, cursor),
  );

export const useCreateSuppression = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: SuppressionInput) => createSuppression(input),
    onSuccess: () => client.invalidateQueries({ queryKey: adminSupportKeys.suppressions() }),
  });
};

export const useDeleteSuppression = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (suppressionId: string) => deleteSuppression(suppressionId),
    onSuccess: () => client.invalidateQueries({ queryKey: adminSupportKeys.suppressions() }),
  });
};
