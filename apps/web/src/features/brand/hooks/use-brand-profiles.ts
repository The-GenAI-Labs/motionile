"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createBrandProfile,
  deleteBrandLogo,
  deleteBrandProfile,
  getBrandProfile,
  listBrandProfiles,
  setDefaultBrandProfile,
  suggestBrandPalette,
  updateBrandProfile,
  uploadBrandLogo,
} from "@/features/brand/api/brand.api";
import { brandKeys } from "@/features/brand/query-keys";
import type {
  BrandProfile,
  BrandProfileCreateInput,
  BrandProfileUpdateInput,
} from "@/features/brand/types/brand.types";
import { flattenCursorPages, getNextPageParam } from "@/lib/api/pagination";

export const useBrandProfiles = () => {
  const query = useInfiniteQuery({
    queryKey: brandKeys.list(),
    queryFn: ({ pageParam }) => listBrandProfiles(pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam,
  });
  return {
    profiles: flattenCursorPages(query.data?.pages),
    isPending: query.isPending,
    isError: query.isError,
    error: query.error,
    hasNextPage: query.hasNextPage,
    isFetchingNextPage: query.isFetchingNextPage,
    fetchNextPage: query.fetchNextPage,
    refetch: query.refetch,
  };
};

export const useBrandProfile = (profileId: string | null) =>
  useQuery({
    queryKey: brandKeys.profile(profileId ?? "new"),
    queryFn: () => getBrandProfile(profileId ?? ""),
    enabled: profileId !== null,
  });

const useStoreProfile = () => {
  const client = useQueryClient();
  return (profile: BrandProfile) => {
    client.setQueryData(brandKeys.profile(profile.id), profile);
    void client.invalidateQueries({ queryKey: brandKeys.list() });
  };
};

export const useCreateBrandProfile = () => {
  const store = useStoreProfile();
  return useMutation({
    mutationFn: (input: BrandProfileCreateInput) => createBrandProfile(input),
    onSuccess: store,
  });
};

export const useUpdateBrandProfile = (profileId: string) => {
  const store = useStoreProfile();
  return useMutation({
    mutationFn: (input: BrandProfileUpdateInput) => updateBrandProfile(profileId, input),
    onSuccess: store,
  });
};

export const useSetDefaultBrandProfile = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (profileId: string) => setDefaultBrandProfile(profileId),
    onSuccess: (profile) => {
      client.setQueryData(brandKeys.profile(profile.id), profile);
      void client.invalidateQueries({ queryKey: brandKeys.profiles() });
    },
  });
};

export const useDeleteBrandProfile = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (profileId: string) => deleteBrandProfile(profileId),
    onSuccess: (_, profileId) => {
      client.removeQueries({ queryKey: brandKeys.profile(profileId) });
      void client.invalidateQueries({ queryKey: brandKeys.profiles() });
    },
  });
};

export const useUploadBrandLogo = (profileId: string) => {
  const store = useStoreProfile();
  return useMutation({
    mutationFn: (file: File) => uploadBrandLogo(profileId, file),
    onSuccess: store,
  });
};

export const useDeleteBrandLogo = (profileId: string) => {
  const store = useStoreProfile();
  return useMutation({
    mutationFn: () => deleteBrandLogo(profileId),
    onSuccess: store,
  });
};

export const useSuggestBrandPalette = (profileId: string) =>
  useMutation({ mutationFn: () => suggestBrandPalette(profileId) });
