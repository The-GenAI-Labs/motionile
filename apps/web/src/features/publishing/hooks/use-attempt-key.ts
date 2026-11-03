"use client";

import { useRef } from "react";

import { ApiError } from "@/lib/api/api-error";

interface Attempt {
  fingerprint: string;
  key: string;
}

const isRetryable = (failure: unknown): boolean => {
  const normalized = ApiError.from(failure);
  return normalized.isTransient || normalized.code === "idempotency_request_in_progress";
};

export const useAttemptKey = () => {
  const attempt = useRef<Attempt | null>(null);

  const keyFor = (fingerprint: string): string => {
    const current = attempt.current;
    if (current?.fingerprint === fingerprint) {
      return current.key;
    }
    const created = { fingerprint, key: crypto.randomUUID() };
    attempt.current = created;
    return created.key;
  };

  const settle = (failure?: unknown): void => {
    if (failure === undefined || failure === null || !isRetryable(failure)) {
      attempt.current = null;
    }
  };

  return { keyFor, settle };
};
