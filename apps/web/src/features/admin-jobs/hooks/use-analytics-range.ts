"use client";

import { parseAsString, useQueryStates } from "nuqs";

import {
  defaultDateRange,
  isValidDateRange,
} from "@/features/admin-billing/schemas/admin-billing.schema";
import type { DateRange } from "@/features/admin-billing/types/admin-billing.types";

const rangeParsers = {
  statsFrom: parseAsString.withDefault(""),
  statsTo: parseAsString.withDefault(""),
};

export const useAnalyticsRange = () => {
  const [params, setParams] = useQueryStates(rangeParsers, { history: "replace" });
  const fallback = defaultDateRange();
  const from = params.statsFrom === "" ? fallback.from : params.statsFrom;
  const to = params.statsTo === "" ? fallback.to : params.statsTo;
  const range = isValidDateRange(from, to) ? { from, to } : fallback;
  const setRange = (next: DateRange) => {
    void setParams({ statsFrom: next.from, statsTo: next.to });
  };
  return { from, to, range, setRange };
};
