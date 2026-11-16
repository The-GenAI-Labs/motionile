"use client";

import type { OnboardingResponse, OnboardingUpdateRequest } from "@motionile/api-contract";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { readOnboarding, updateOnboarding } from "@/features/onboarding/api/onboarding.api";
import {
  forgetLegacyOnboarding,
  readLegacyOnboarding,
} from "@/features/onboarding/legacy-onboarding";
import { onboardingKeys } from "@/features/onboarding/query-keys";
import { ApiError } from "@/lib/api/api-error";

const WELCOME_ENTRY_INVALID = "welcome_entry_invalid";

const isForeignWelcomeEntry = (error: unknown): boolean =>
  error instanceof ApiError && error.code === WELCOME_ENTRY_INVALID;

const migrateLegacy = async (
  current: OnboardingResponse,
  update: OnboardingUpdateRequest,
): Promise<OnboardingResponse> => {
  try {
    return await updateOnboarding(update);
  } catch (error) {
    if (!isForeignWelcomeEntry(error)) {
      throw error;
    }
    const tourOnly: OnboardingUpdateRequest = {};
    if (update.tourStarted === true) {
      tourOnly.tourStarted = true;
    }
    if (update.tourDismissed === true) {
      tourOnly.tourDismissed = true;
    }
    return Object.keys(tourOnly).length > 0 ? updateOnboarding(tourOnly) : current;
  }
};

export const loadOnboarding = async (): Promise<OnboardingResponse> => {
  const current = await readOnboarding();
  const legacy = readLegacyOnboarding(current);
  if (!legacy.present) {
    return current;
  }
  const migrated = legacy.update === null ? current : await migrateLegacy(current, legacy.update);
  forgetLegacyOnboarding();
  return migrated;
};

type OnboardingChange = Parameters<typeof updateOnboarding>[0];

const applied = (state: OnboardingResponse, update: OnboardingChange): OnboardingResponse => ({
  tourStarted: state.tourStarted || update.tourStarted === true,
  tourDismissed: state.tourDismissed || update.tourDismissed === true,
  welcomeDismissedFor: update.welcomeDismissedFor ?? state.welcomeDismissedFor,
});

export const useOnboardingState = () =>
  useQuery({ queryKey: onboardingKeys.state(), queryFn: loadOnboarding, staleTime: Infinity });

export const useUpdateOnboarding = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: updateOnboarding,
    onMutate: async (update) => {
      await client.cancelQueries({ queryKey: onboardingKeys.state() });
      const previous = client.getQueryData<OnboardingResponse>(onboardingKeys.state());
      if (previous !== undefined) {
        client.setQueryData(onboardingKeys.state(), applied(previous, update));
      }
      return { previous };
    },
    onError: (_error, _update, context) => {
      if (context?.previous !== undefined) {
        client.setQueryData(onboardingKeys.state(), context.previous);
      }
    },
    onSuccess: (data) => {
      client.setQueryData(onboardingKeys.state(), data);
    },
  });
};

export const useOnboarding = () => {
  const state = useOnboardingState();
  const update = useUpdateOnboarding();
  const data = state.data;
  return {
    hydrated: data !== undefined,
    guideStarted: data?.tourStarted ?? false,
    guideDismissed: data?.tourDismissed ?? false,
    welcomeDismissedFor: data?.welcomeDismissedFor ?? null,
    startGuide: () => {
      update.mutate({ tourStarted: true });
    },
    dismissGuide: () => {
      update.mutate({ tourDismissed: true });
    },
    dismissWelcome: (entryId: string) => {
      update.mutate({ welcomeDismissedFor: entryId });
    },
  };
};
