"use client";

import { parseAsInteger, useQueryState } from "nuqs";

import {
  DEFAULT_STATISTICS_DAYS,
  STATISTICS_RANGES,
} from "@/features/admin-publishing/schemas/admin-publishing.schema";

const isKnownRange = (days: number | null): days is (typeof STATISTICS_RANGES)[number] =>
  STATISTICS_RANGES.some((range) => range === days);

export const useStatisticsRange = () => {
  const [days, setDays] = useQueryState("days", parseAsInteger);
  const selected = isKnownRange(days) ? days : DEFAULT_STATISTICS_DAYS;
  const select = (next: number) => {
    void setDays(next === DEFAULT_STATISTICS_DAYS ? null : next);
  };
  return { days: selected, select };
};
