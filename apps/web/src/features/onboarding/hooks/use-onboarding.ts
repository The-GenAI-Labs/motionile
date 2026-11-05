"use client";

import { useEffect } from "react";

import { useOnboardingStore } from "@/features/onboarding/store/onboarding.store";

export const useOnboarding = () => {
  const state = useOnboardingStore();
  useEffect(() => {
    if (!useOnboardingStore.getState().hydrated) {
      void Promise.resolve(useOnboardingStore.persist.rehydrate()).finally(() => {
        useOnboardingStore.getState().markHydrated();
      });
    }
  }, []);
  return state;
};
