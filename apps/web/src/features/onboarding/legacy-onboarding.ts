import type { OnboardingResponse, OnboardingUpdateRequest } from "@motionile/api-contract";

import {
  LEGACY_ONBOARDING_STORAGE_KEY,
  legacyOnboardingSchema,
} from "@/features/onboarding/schemas/onboarding.schema";

export type LegacyOnboarding =
  { present: false } | { present: true; update: OnboardingUpdateRequest | null };

const NOTHING_STORED: LegacyOnboarding = { present: false };

const readRaw = (): string | null => {
  try {
    return localStorage.getItem(LEGACY_ONBOARDING_STORAGE_KEY);
  } catch {
    return null;
  }
};

const parseRaw = (raw: string): unknown => {
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
};

export const legacyUpdate = (
  stored: unknown,
  current: OnboardingResponse,
): OnboardingUpdateRequest | null => {
  const parsed = legacyOnboardingSchema.safeParse(stored);
  if (!parsed.success) {
    return null;
  }
  const { guideStarted, guideDismissed, welcomeDismissedFor } = parsed.data.state;
  const update: OnboardingUpdateRequest = {};
  if (guideStarted === true && !current.tourStarted) {
    update.tourStarted = true;
  }
  if (guideDismissed === true && !current.tourDismissed) {
    update.tourDismissed = true;
  }
  if (typeof welcomeDismissedFor === "string" && current.welcomeDismissedFor === null) {
    update.welcomeDismissedFor = welcomeDismissedFor;
  }
  return Object.keys(update).length > 0 ? update : null;
};

export const readLegacyOnboarding = (current: OnboardingResponse): LegacyOnboarding => {
  const raw = readRaw();
  if (raw === null) {
    return NOTHING_STORED;
  }
  return { present: true, update: legacyUpdate(parseRaw(raw), current) };
};

export const forgetLegacyOnboarding = (): void => {
  try {
    localStorage.removeItem(LEGACY_ONBOARDING_STORAGE_KEY);
  } catch {
    return;
  }
};
