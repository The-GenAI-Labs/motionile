import * as contract from "@motionile/api-contract";

import type { ContactSubmission } from "@/features/support/types/support.types";
import { apiClient } from "@/lib/api/client";

export const sendContactMessage = async ({ input, turnstileToken }: ContactSubmission) =>
  contract.zSupportCreateContactMessageResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/contact",
        contract.zSupportCreateContactMessageBody.parse(input),
        { headers: { "X-Turnstile-Token": turnstileToken } },
      )
    ).data,
  );
