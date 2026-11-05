"use client";

import { useMutation } from "@tanstack/react-query";

import { createReport } from "@/features/reports/api/reports.api";
import type { ReportSubmission } from "@/features/reports/types/reports.types";

export const useCreateReport = () =>
  useMutation({ mutationFn: (submission: ReportSubmission) => createReport(submission) });
