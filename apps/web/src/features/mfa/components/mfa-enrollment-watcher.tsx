"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useMfaStatus } from "@/features/mfa/hooks/use-mfa";
import { ApiError } from "@/lib/api/api-error";
import { MFA_ENROLLMENT_PATH } from "@/lib/auth/routes";

export const MFA_ENROLLMENT_REQUIRED = "mfa_enrollment_required";

export const isMfaEnrollmentRequired = (error: unknown): boolean =>
  error !== null && error !== undefined && ApiError.from(error).code === MFA_ENROLLMENT_REQUIRED;

export function MfaEnrollmentWatcher() {
  const client = useQueryClient();
  const router = useRouter();
  const status = useMfaStatus();
  const mustEnrol = status.data?.required === true && !status.data.enrolled;
  useEffect(() => {
    const sendToEnrollment = () => {
      router.replace(MFA_ENROLLMENT_PATH);
    };
    if (mustEnrol) {
      sendToEnrollment();
      return;
    }
    const queries = client.getQueryCache();
    const mutations = client.getMutationCache();
    if (queries.getAll().some((query) => isMfaEnrollmentRequired(query.state.error))) {
      sendToEnrollment();
      return;
    }
    const stopQueries = queries.subscribe((event) => {
      if (event.type === "updated" && isMfaEnrollmentRequired(event.query.state.error))
        sendToEnrollment();
    });
    const stopMutations = mutations.subscribe((event) => {
      if (event.type === "updated" && isMfaEnrollmentRequired(event.mutation.state.error))
        sendToEnrollment();
    });
    return () => {
      stopQueries();
      stopMutations();
    };
  }, [client, router, mustEnrol]);
  return null;
}
