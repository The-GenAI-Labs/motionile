"use client";

import { useQuery } from "@tanstack/react-query";

import { getMediaUsage } from "@/features/admin-media/api/admin-media.api";
import { adminMediaKeys } from "@/features/admin-media/query-keys";

export const useMediaUsage = (days: number) =>
  useQuery({ queryKey: adminMediaKeys.usage(days), queryFn: () => getMediaUsage(days) });
