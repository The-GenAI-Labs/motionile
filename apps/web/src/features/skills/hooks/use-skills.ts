"use client";

import {
  keepPreviousData,
  skipToken,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  createSkill,
  deleteSkill,
  disableSkill,
  enableSkill,
  exportSkill,
  getSkill,
  getSkillVersion,
  importSkill,
  listSkills,
  listSkillVersions,
  rollbackSkill,
  updateSkill,
  validateSkillArchive,
  validateSkillDraft,
} from "@/features/skills/api/skills.api";
import { skillKeys } from "@/features/skills/query-keys";
import { SCAN_POLL_INTERVAL_MS } from "@/features/skills/schemas/skills.schema";
import type {
  ImportInput,
  SkillDraft,
  SkillFilters,
  UserSkill,
  UserSkillDetail,
} from "@/features/skills/types/skills.types";
import { flattenCursorPages, getNextPageParam } from "@/lib/api/pagination";
import { downloadBlob } from "@/lib/utils/download";

const DRAFT_VALIDATION_KEEP_MS = 60_000;

const isScanning = (skills: readonly Pick<UserSkill, "latestScanStatus">[]): boolean =>
  skills.some((skill) => skill.latestScanStatus === "pending");

export const useSkillList = (filters: SkillFilters) => {
  const query = useInfiniteQuery({
    queryKey: skillKeys.list(filters),
    queryFn: ({ pageParam }) => listSkills(filters, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam,
    refetchInterval: (current) =>
      isScanning(flattenCursorPages(current.state.data?.pages)) ? SCAN_POLL_INTERVAL_MS : false,
  });
  return {
    skills: flattenCursorPages(query.data?.pages),
    system: query.data?.pages[0]?.system ?? [],
    isPending: query.isPending,
    isError: query.isError,
    error: query.error,
    refetch: query.refetch,
    hasNextPage: query.hasNextPage,
    isFetchingNextPage: query.isFetchingNextPage,
    fetchNextPage: query.fetchNextPage,
  };
};

export const useSkill = (skillId: string) =>
  useQuery({
    queryKey: skillKeys.detail(skillId),
    queryFn: () => getSkill(skillId),
    refetchInterval: (current) =>
      current.state.data?.versions.some((version) => version.scanStatus === "pending")
        ? SCAN_POLL_INTERVAL_MS
        : false,
  });

export const useSkillVersions = (skillId: string) =>
  useQuery({
    queryKey: skillKeys.versions(skillId),
    queryFn: () => listSkillVersions(skillId),
    refetchInterval: (current) =>
      current.state.data?.items.some((version) => version.scanStatus === "pending")
        ? SCAN_POLL_INTERVAL_MS
        : false,
  });

export const useSkillVersion = (skillId: string, number: number | null) =>
  useQuery({
    queryKey: skillKeys.version(skillId, number ?? 0),
    queryFn: number === null ? skipToken : () => getSkillVersion(skillId, number),
    refetchInterval: (current) =>
      current.state.data?.scanStatus === "pending" ? SCAN_POLL_INTERVAL_MS : false,
  });

const useInvalidateSkills = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: skillKeys.all });
};

const useStoreDetail = () => {
  const client = useQueryClient();
  return async (detail: UserSkillDetail) => {
    client.setQueryData(skillKeys.detail(detail.id), detail);
    await client.invalidateQueries({ queryKey: skillKeys.all });
  };
};

export const useCreateSkill = () => {
  const store = useStoreDetail();
  return useMutation({
    mutationFn: (draft: SkillDraft) => createSkill(draft),
    onSuccess: store,
  });
};

export const useUpdateSkill = (skillId: string) => {
  const store = useStoreDetail();
  return useMutation({
    mutationFn: (draft: SkillDraft) => updateSkill(skillId, draft),
    onSuccess: store,
  });
};

export const useSetSkillEnabled = () => {
  const store = useStoreDetail();
  return useMutation({
    mutationFn: ({ skillId, enabled }: { skillId: string; enabled: boolean }) =>
      enabled ? enableSkill(skillId) : disableSkill(skillId),
    onSuccess: store,
  });
};

export const useDeleteSkill = () => {
  const invalidate = useInvalidateSkills();
  return useMutation({
    mutationFn: (skillId: string) => deleteSkill(skillId),
    onSuccess: invalidate,
  });
};

export const useRollbackSkill = (skillId: string) => {
  const store = useStoreDetail();
  return useMutation({
    mutationFn: (version: number) => rollbackSkill(skillId, version),
    onSuccess: store,
  });
};

export const useImportSkill = () => {
  const store = useStoreDetail();
  return useMutation({
    mutationFn: (input: ImportInput) => importSkill(input),
    onSuccess: (result) => store(result.skill),
  });
};

export const useValidateArchive = () =>
  useMutation({ mutationFn: (input: ImportInput) => validateSkillArchive(input) });

export const useExportSkill = () =>
  useMutation({
    mutationFn: ({ skillId, slug, version }: { skillId: string; slug: string; version?: number }) =>
      exportSkill(skillId, slug, version),
    onSuccess: ({ filename, blob }) => {
      downloadBlob(filename, blob);
    },
  });

export const useDraftValidation = (draft: SkillDraft | null) =>
  useQuery({
    queryKey: skillKeys.draftValidation(draft),
    queryFn: draft === null ? skipToken : () => validateSkillDraft(draft),
    staleTime: Infinity,
    gcTime: DRAFT_VALIDATION_KEEP_MS,
    retry: false,
    placeholderData: keepPreviousData,
  });
