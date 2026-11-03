"use client";

import { zPlatform, zPublicationStatus } from "@motionile/api-contract";
import { parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";

import {
  isUuid,
  monitorProblems,
} from "@/features/admin-publishing/schemas/admin-publishing.schema";
import type { MonitorFilters } from "@/features/admin-publishing/types/admin-publishing.types";

export const monitorFilterParsers = {
  status: parseAsStringLiteral(zPublicationStatus.options),
  platform: parseAsStringLiteral(zPlatform.options),
  problem: parseAsStringLiteral(monitorProblems),
  user: parseAsString.withDefault(""),
};

export const useMonitorFilterState = () =>
  useQueryStates(monitorFilterParsers, { history: "replace" });

type MonitorFilterState = ReturnType<typeof useMonitorFilterState>[0];

export const toMonitorFilters = (state: MonitorFilterState): MonitorFilters => ({
  ...(state.status === null ? {} : { status: state.status }),
  ...(state.platform === null ? {} : { platform: state.platform }),
  ...(state.problem === null ? {} : { problem: state.problem }),
  ...(isUuid(state.user.trim()) ? { userId: state.user.trim() } : {}),
});
