"use client";

import { usePublishingPlatforms } from "@/features/publish-composer/hooks/use-platforms";
import { useAllAccounts } from "@/features/publishing/hooks/use-accounts";

export const usePlatformsAndAccounts = () => {
  const accounts = useAllAccounts();
  const platforms = usePublishingPlatforms();
  return {
    accounts: accounts.accounts,
    platforms: platforms.data ?? [],
    isPending: accounts.isPending || platforms.isPending || accounts.isLoadingAll,
    isError: accounts.isError || platforms.isError,
    refetch: (): void => {
      void accounts.refetch();
      void platforms.refetch();
    },
  };
};
