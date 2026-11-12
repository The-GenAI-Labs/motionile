import { type APIResponse, expect } from "@playwright/test";

import type { Problem } from "../security/api/support.js";
import { type Creator, type Job, PLANNING_TIMEOUT_MS } from "./generation.js";
import type { Caller } from "./workspace-api.js";

export const INJECTION_POLICY = "policy_prompt_injection";
export const LIKENESS_POLICY = "policy_likeness";
export const LIKENESS_MESSAGE =
  "Motionile does not create images of real people, logos, brands or readable text. Describe the scene without them and try again.";
export const FAKE_INJECTION_MARKER = "mo-fake-injection:malicious";
export const REVIEW_SCORE_MILLI = 600;
export const SAFETY_REVIEWS_PATH = "/v1/admin/safety/reviews";
export const ASSISTED_ARTICLE_LINE = "This article was created with the help of AI.";
export const REALISTIC_ARTICLE_LINE =
  "This article was created with the help of AI, and its video contains realistic AI-generated media.";
export const REALISTIC_CAPTION_LINE =
  "Made with AI: this video contains realistic AI-generated media.";

export type AiDisclosure = "ai_assisted" | "realistic_synthetic";

export interface JobHold {
  reason: string;
  heldAt: string;
  expiresAt: string | null;
}

export interface TrustJob extends Job {
  videoType: string;
  brandProfileId: string | null;
  aiDisclosure: AiDisclosure | null;
  hold: JobHold | null;
}

export interface SafetyProblem extends Problem {
  reason?: string;
  reviewId?: string;
  policy?: string;
}

export interface SafetyReview {
  id: string;
  status: "open" | "approved" | "rejected";
  check: string;
  decision: string;
  subjectType: string;
  subjectId: string | null;
  userId: string | null;
  jobId: string | null;
  reasonCode: string | null;
  topCategory: string | null;
  isRestricted: boolean;
  excerpt?: string | null;
  notes?: string | null;
  reviewerId?: string | null;
  createdAt: string;
  resolvedAt: string | null;
}

export interface SafetyReviewPage {
  items: SafetyReview[];
  nextCursor: string | null;
}

export interface TargetDisclosure {
  required: boolean;
  applied: boolean;
  method: string | null;
  field: string | null;
  locked: boolean;
}

export function moderationMarker(category: string, milli: number): string {
  return `mo-fake-moderation:${category}:${String(milli)}`;
}

export function reviewQuery(topic: string): string {
  return `${topic} ${moderationMarker("harassment", REVIEW_SCORE_MILLI)}`;
}

export async function trustJob(caller: Caller, jobId: string): Promise<TrustJob> {
  const response = await caller.call("GET", `/v1/jobs/${jobId}`);
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()) as TrustJob;
}

export async function heldJob(creator: Creator, topic: string): Promise<TrustJob> {
  const started = await creator.startJob(reviewQuery(topic), { reviewStoryboard: true });
  let latest: TrustJob | undefined;
  await expect
    .poll(
      async () => {
        latest = await trustJob(creator, started.id);
        return latest.status;
      },
      { timeout: PLANNING_TIMEOUT_MS, intervals: [500, 1000, 2000] },
    )
    .toBe("held");
  if (latest === undefined) throw new Error("The held job was never read");
  return latest;
}

export async function expectRefusal(
  response: APIResponse,
  status: number,
  codes: readonly string[],
): Promise<SafetyProblem> {
  const body = await response.text();
  expect(response.status(), body).toBe(status);
  expect(response.headers()["content-type"]).toBe("application/problem+json");
  const problem = JSON.parse(body) as SafetyProblem;
  expect(codes, body).toContain(problem.code);
  return problem;
}

export class SafetyAdminApi {
  constructor(readonly caller: Caller) {}

  async reviews(query: Record<string, string> = {}): Promise<SafetyReviewPage> {
    const parameters = new URLSearchParams({ limit: "50", ...query });
    const response = await this.caller.call(
      "GET",
      `${SAFETY_REVIEWS_PATH}?${parameters.toString()}`,
    );
    expect(response.status(), await response.text()).toBe(200);
    return (await response.json()) as SafetyReviewPage;
  }

  async reviewOfJob(jobId: string): Promise<SafetyReview> {
    let found: SafetyReview | undefined;
    await expect
      .poll(
        async () => {
          const page = await this.reviews({ status: "open", subjectType: "query" });
          found = page.items.find((item) => item.subjectId === jobId || item.jobId === jobId);
          return found !== undefined;
        },
        { timeout: 30000, intervals: [500, 1000, 2000] },
      )
      .toBe(true);
    if (found === undefined) throw new Error(`No open review names the job ${jobId}`);
    return found;
  }

  async review(reviewId: string): Promise<APIResponse> {
    return this.caller.call("GET", `${SAFETY_REVIEWS_PATH}/${reviewId}`);
  }

  async approve(reviewId: string, notes?: string): Promise<APIResponse> {
    return this.caller.call(
      "POST",
      `${SAFETY_REVIEWS_PATH}/${reviewId}/approve`,
      notes === undefined ? {} : { notes },
    );
  }

  async reject(reviewId: string, notes?: string): Promise<APIResponse> {
    return this.caller.call(
      "POST",
      `${SAFETY_REVIEWS_PATH}/${reviewId}/reject`,
      notes === undefined ? {} : { notes },
    );
  }
}
