import * as contract from "@motionile/api-contract";

import type { ReportSubmission } from "@/features/reports/types/reports.types";
import { apiClient } from "@/lib/api/client";

export const createReport = async ({ input, turnstileToken, signedIn }: ReportSubmission) =>
  contract.zReportsCreateReportResponse.parse(
    (
      await apiClient.post<unknown>("/v1/reports", contract.zReportsCreateReportBody.parse(input), {
        authenticated: signedIn,
        headers: turnstileToken === null ? {} : { "X-Turnstile-Token": turnstileToken },
      })
    ).data,
  );
