"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  actOnReport,
  getReport,
  liftLimits,
  listReports,
  unblockShareLink,
} from "@/features/admin-moderation/api/admin-moderation.api";
import { adminModerationKeys } from "@/features/admin-moderation/query-keys";
import type {
  ReportActionInput,
  ReportFilters,
} from "@/features/admin-moderation/types/admin-moderation.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useReports = (filters: ReportFilters) =>
  useCursorList(adminModerationKeys.list(filters), (cursor) => listReports(filters, cursor));

export const useReport = (reportId: string) =>
  useQuery({ queryKey: adminModerationKeys.detail(reportId), queryFn: () => getReport(reportId) });

const useInvalidateModeration = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: adminModerationKeys.all });
};

export const useReportAction = () => {
  const client = useQueryClient();
  const invalidate = useInvalidateModeration();
  return useMutation({
    mutationFn: (input: ReportActionInput) => actOnReport(input),
    onSuccess: (report) => {
      client.setQueryData(adminModerationKeys.detail(report.id), report);
      return invalidate();
    },
  });
};

export const useLiftLimits = () => {
  const invalidate = useInvalidateModeration();
  return useMutation({ mutationFn: (userId: string) => liftLimits(userId), onSuccess: invalidate });
};

export const useUnblockShareLink = () => {
  const invalidate = useInvalidateModeration();
  return useMutation({
    mutationFn: (shareLinkId: string) => unblockShareLink(shareLinkId),
    onSuccess: invalidate,
  });
};
