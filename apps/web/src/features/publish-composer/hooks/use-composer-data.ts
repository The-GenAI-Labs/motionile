"use client";

import { usePublishingPlatforms } from "@/features/publish-composer/hooks/use-platforms";
import { rulesMapFrom, withUsableLimits } from "@/features/publish-composer/rules";
import { useAllAccounts } from "@/features/publishing/hooks/use-accounts";

export const usePlatformsAndAccounts = () => {
  const accounts = useAllAccounts();
  const platforms = usePublishingPlatforms();
  const entries = withUsableLimits(platforms.data ?? []);
  return {
    accounts: accounts.accounts,
    platforms: entries,
    rules: rulesMapFrom(entries),
    isPending: accounts.isPending || platforms.isPending || accounts.isLoadingAll,
    isError: accounts.isError || platforms.isError,
    refetch: (): void => {
      void accounts.refetch();
      void platforms.refetch();
    },
  };
};
