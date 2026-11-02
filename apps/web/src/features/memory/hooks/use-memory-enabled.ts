"use client";

import { useQueryClient } from "@tanstack/react-query";

import { memoryKeys } from "@/features/memory/query-keys";
import { useUpdatePreferences, useUserPreferences } from "@/features/users/hooks/use-user-settings";

export const useMemoryEnabled = () => {
  const preferences = useUserPreferences();
  const update = useUpdatePreferences();
  const client = useQueryClient();
  const setMemoryEnabled = async (memoryEnabled: boolean) => {
    const current = preferences.data;
    if (current === undefined) {
      throw new Error("Preferences are not loaded.");
    }
    await update.mutateAsync({
      defaultStyle: current.defaultStyle,
      pace: current.pace,
      language: current.language,
      depth: current.depth,
      defaultAspect: current.defaultAspect,
      captionsEnabled: current.captionsEnabled,
      defaultVoiceId: current.defaultVoiceId,
      webSearchDefault: current.webSearchDefault,
      memoryEnabled,
    });
    await client.invalidateQueries({ queryKey: memoryKeys.summary() });
  };
  return {
    memoryEnabled: preferences.data?.memoryEnabled ?? null,
    isReady: preferences.isSuccess,
    isError: preferences.isError,
    error: preferences.error,
    isUpdating: update.isPending,
    setMemoryEnabled,
  };
};
