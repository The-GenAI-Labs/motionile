"use client";

import { useMutation } from "@tanstack/react-query";

import { startOAuth } from "@/features/publishing/api/publishing.api";
import type { OAuthStartInput } from "@/features/publishing/types/publishing.types";

export const useStartOAuth = () =>
  useMutation({
    mutationFn: (input: OAuthStartInput) => startOAuth(input),
    onSuccess: (url) => {
      window.location.assign(url);
    },
  });
