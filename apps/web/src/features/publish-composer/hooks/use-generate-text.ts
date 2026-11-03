"use client";

import { useMutation } from "@tanstack/react-query";

import { generateArticle, generateCaption } from "@/features/publish-composer/api/composer.api";
import type { GenerateTextInput } from "@/features/publish-composer/types/composer.types";

export const useGenerateCaption = () =>
  useMutation({ mutationFn: (input: GenerateTextInput) => generateCaption(input) });

export const useGenerateArticle = () =>
  useMutation({ mutationFn: (input: GenerateTextInput) => generateArticle(input) });
