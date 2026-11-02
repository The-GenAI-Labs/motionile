"use client";

import {
  keepPreviousData,
  skipToken,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useRef } from "react";

import { creditsKeys } from "@/features/credits/query-keys";
import { isRetryableSubmitError } from "@/features/generation/errors";
import { generationKeys } from "@/features/generation/query-keys";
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
  trySkill,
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
  TryRequest,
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

interface PendingTry {
  fingerprint: string;
  idempotencyKey: string;
}

export const useTrySkill = (skillId: string) => {
  const client = useQueryClient();
  const pendingAttempt = useRef<PendingTry | null>(null);
  const mutation = useMutation({
    mutationKey: skillKeys.try(skillId),
    mutationFn: (input: { request: TryRequest; idempotencyKey: string }) =>
      trySkill(skillId, input),
  });

  const submit = async (request: TryRequest) => {
    const fingerprint = JSON.stringify(request);
    const previous = pendingAttempt.current;
    const idempotencyKey =
      previous?.fingerprint === fingerprint ? previous.idempotencyKey : crypto.randomUUID();
    pendingAttempt.current = { fingerprint, idempotencyKey };
    try {
      const job = await mutation.mutateAsync({ request, idempotencyKey });
      pendingAttempt.current = null;
      client.setQueryData(generationKeys.job(job.id), job);
      void client.invalidateQueries({ queryKey: generationKeys.jobs() });
      void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
      return job;
    } catch (failure) {
      if (!isRetryableSubmitError(failure)) {
        pendingAttempt.current = null;
      }
      return null;
    }
  };

  return { submit, error: mutation.error, isSubmitting: mutation.isPending, reset: mutation.reset };
};
