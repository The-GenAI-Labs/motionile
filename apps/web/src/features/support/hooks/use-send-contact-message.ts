"use client";

import { useMutation } from "@tanstack/react-query";

import { sendContactMessage } from "@/features/support/api/support.api";
import type { ContactSubmission } from "@/features/support/types/support.types";

export const useSendContactMessage = () =>
  useMutation({ mutationFn: (submission: ContactSubmission) => sendContactMessage(submission) });
