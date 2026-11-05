import * as contract from "@motionile/api-contract";

import { MODERATION_PAGE_SIZE } from "@/features/admin-moderation/schemas/admin-moderation.schema";
import type {
  ReportActionInput,
  ReportFilters,
} from "@/features/admin-moderation/types/admin-moderation.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/admin/moderation";

const reportPath = (reportId: string): string =>
  `${BASE}/reports/${contract.zAdminModerationGetReportPath.parse({ report_id: reportId }).report_id}`;

export const listReports = async (filters: ReportFilters, cursor?: string) =>
  contract.zAdminModerationListReportsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/reports`, {
        authenticated: true,
        params: contract.zAdminModerationListReportsQuery.parse({
          ...filters,
          cursor,
          limit: MODERATION_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const getReport = async (reportId: string) =>
  contract.zAdminModerationGetReportResponse.parse(
    (await apiClient.get<unknown>(reportPath(reportId), { authenticated: true })).data,
  );

const actionBody = ({ action, resolution, hours }: ReportActionInput) => {
  const base = resolution === null ? {} : { resolution };
  if (action === "apply-limits") {
    return contract.zAdminModerationApplyLimitsBody.parse({
      ...base,
      ...(hours === null ? {} : { hours }),
    });
  }
  return contract.zAdminModerationDismissReportBody.parse(base);
};

export const actOnReport = async (input: ReportActionInput) =>
  contract.zAdminModerationDismissReportResponse.parse(
    (
      await apiClient.post<unknown>(
        `${reportPath(input.reportId)}/${input.action}`,
        actionBody(input),
        { authenticated: true },
      )
    ).data,
  );

export const liftLimits = async (userId: string) => {
  const path = contract.zAdminModerationLiftLimitsPath.parse({ user_id: userId });
  return contract.zAdminModerationLiftLimitsResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/users/${path.user_id}/lift-limits`, undefined, {
        authenticated: true,
      })
    ).data,
  );
};

export const unblockShareLink = async (shareLinkId: string) => {
  const path = contract.zAdminModerationUnblockShareLinkPath.parse({
    share_link_id: shareLinkId,
  });
  return contract.zAdminModerationUnblockShareLinkResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/share-links/${path.share_link_id}/unblock`,
        undefined,
        { authenticated: true },
      )
    ).data,
  );
};
