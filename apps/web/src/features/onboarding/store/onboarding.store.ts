import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

import { ONBOARDING_STORAGE_KEY } from "@/features/onboarding/schemas/onboarding.schema";

interface OnboardingState {
  guideStarted: boolean;
  guideDismissed: boolean;
  welcomeDismissedFor: string | null;
  hydrated: boolean;
  startGuide: () => void;
  dismissGuide: () => void;
  dismissWelcome: (entryId: string) => void;
  markHydrated: () => void;
}

export const useOnboardingStore = create<OnboardingState>()(
  persist(
    (set) => ({
      guideStarted: false,
      guideDismissed: false,
      welcomeDismissedFor: null,
      hydrated: false,
      dismissGuide: () => {
        set({ guideDismissed: true });
      },
      startGuide: () => {
        set({ guideStarted: true });
      },
      dismissWelcome: (entryId) => {
        set({ welcomeDismissedFor: entryId });
      },
      markHydrated: () => {
        set({ hydrated: true });
      },
    }),
    {
      name: ONBOARDING_STORAGE_KEY,
      storage: createJSONStorage(() => localStorage),
      skipHydration: true,
      partialize: (state) => ({
        guideStarted: state.guideStarted,
        guideDismissed: state.guideDismissed,
        welcomeDismissedFor: state.welcomeDismissedFor,
      }),
      onRehydrateStorage: () => (state) => {
        state?.markHydrated();
      },
    },
  ),
);
