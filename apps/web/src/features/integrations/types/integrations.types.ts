import type {
  zApiKeyCreatedView,
  zApiKeyCreateRequest,
  zApiKeyView,
  zGrantView,
  zScopeName,
} from "@motionile/api-contract";
import type { z } from "zod";

export type Grant = z.output<typeof zGrantView>;
export type ApiKey = z.output<typeof zApiKeyView>;
export type CreatedApiKey = z.output<typeof zApiKeyCreatedView>;
export type ApiKeyCreateInput = z.input<typeof zApiKeyCreateRequest>;
export type Scope = z.output<typeof zScopeName>;

export interface GrantLimitInput {
  grantId: string;
  dailyCreditLimit: number;
}
