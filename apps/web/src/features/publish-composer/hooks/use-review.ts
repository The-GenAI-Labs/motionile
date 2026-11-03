"use client";

import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";

import {
  createPublication,
  estimatePublication,
  renderArticle,
  updatePublication,
  validatePublication,
} from "@/features/publish-composer/api/composer.api";
import {
  buildCreateRequest,
  buildUpdateRequest,
  type RequestContext,
  requestFingerprint,
} from "@/features/publish-composer/schemas/composer.schema";
import type {
  ComposerFormValues,
  ReviewResult,
} from "@/features/publish-composer/types/composer.types";
import { ApiError } from "@/lib/api/api-error";

const LOST_DRAFT_CODES = new Set(["publication_not_editable", "publication_not_found"]);

export const renderStaleArticles = async (
  values: ComposerFormValues,
): Promise<ComposerFormValues> => ({
  ...values,
  targets: await Promise.all(
    values.targets.map(async (target) => {
      const { article } = target;
      if (article === null || article.markdown === article.renderedMarkdown) {
        return target;
      }
      const { html } = await renderArticle(article.markdown);
      return { ...target, article: { ...article, html, renderedMarkdown: article.markdown } };
    }),
  ),
});

const runReview = async (
  draftId: string | null,
  values: ComposerFormValues,
  context: RequestContext,
): Promise<ReviewResult> => {
  const publication =
    draftId === null
      ? await createPublication(buildCreateRequest(values, context))
      : await updatePublication(draftId, buildUpdateRequest(values, context));
  const validation = await validatePublication(publication.id);
  try {
    const estimate = await estimatePublication(publication.id);
    return {
      publication,
      validation,
      estimate,
      estimateFailed: false,
      fingerprint: requestFingerprint(values, context),
    };
  } catch {
    return {
      publication,
      validation,
      estimate: null,
      estimateFailed: true,
      fingerprint: requestFingerprint(values, context),
    };
  }
};

interface ReviewInput {
  values: ComposerFormValues;
  context: RequestContext;
}

export const usePublicationReview = () => {
  const draftId = useRef<string | null>(null);
  const [result, setResult] = useState<ReviewResult | null>(null);
  const mutation = useMutation({
    mutationFn: ({ values, context }: ReviewInput) => runReview(draftId.current, values, context),
    onSuccess: (next) => {
      draftId.current = next.publication.id;
      setResult(next);
    },
    onError: (error) => {
      if (LOST_DRAFT_CODES.has(ApiError.from(error).code)) {
        draftId.current = null;
        setResult(null);
      }
    },
  });
  return {
    result,
    error: mutation.error,
    isReviewing: mutation.isPending,
    review: (input: ReviewInput) => mutation.mutateAsync(input).catch(() => null),
    reset: () => {
      mutation.reset();
    },
  };
};
