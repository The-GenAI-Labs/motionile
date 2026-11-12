import { randomUUID } from "node:crypto";

import { type APIResponse, expect } from "@playwright/test";

import type { UploadPart } from "./auth.js";
import { sendForm } from "./forms.js";
import type { Caller } from "./workspace-api.js";

export const BRAND_FONTS_PATH = "/v1/brand/fonts";
export const ADMIN_BRAND_FONTS_PATH = "/v1/admin/brand/fonts";
export const HEADING_FONT = "poppins";
export const HEADING_FAMILY = "Poppins";
export const BODY_FONT = "inter";
export const BODY_FAMILY = "Inter";

export interface BrandPalette {
  background: string;
  surface: string;
  text: string;
  mutedText: string;
  accent: string;
  secondary: string;
}

export const BRAND_PALETTE: BrandPalette = {
  background: "#0B1D3A",
  surface: "#132B52",
  text: "#FFFFFF",
  mutedText: "#C7D2E5",
  accent: "#FFB000",
  secondary: "#7FA7E0",
};

export const LOW_CONTRAST_PALETTE: BrandPalette = { ...BRAND_PALETTE, mutedText: "#1A2B44" };

export interface BrandLogo {
  assetId: string;
  format: "png" | "svg";
  width: number;
  height: number;
  url: string;
  thumbnailUrl: string;
  svgUrl: string | null;
  expiresAt: string;
}

export interface EndCard {
  enabled: boolean;
  ctaText?: string | null;
  handle?: string | null;
  url?: string | null;
  durationMs?: number;
  showCredits?: boolean;
}

export interface Pronunciation {
  term: string;
  spokenAs?: string | null;
  ipa?: string | null;
  caseSensitive?: boolean;
  wholeWord?: boolean;
}

export interface BrandProfile {
  id: string;
  name: string;
  isDefault: boolean;
  niche: string | null;
  audience: string | null;
  tonePreset: string;
  toneNotes: string | null;
  language: string;
  palette: BrandPalette;
  headingFont: string;
  bodyFont: string;
  logo: BrandLogo | null;
  intro: { enabled: boolean; durationMs: number; motion: string };
  watermark: { enabled: boolean; position: string; opacityPercent: number; scalePercent: number };
  captionStyle: Record<string, unknown>;
  endCard: EndCard;
  defaultHashtags: string[];
  bannedWords: string[];
  pronunciations: Pronunciation[];
  pronunciationSync: { status: string };
  createdAt: string;
  updatedAt: string;
}

export interface BrandProfilePage {
  items: BrandProfile[];
  nextCursor: string | null;
}

export interface BrandFont {
  key: string;
  family: string;
  category: string;
  scripts: string[];
}

export function stableProfile(profile: BrandProfile): Record<string, unknown> {
  const { logo, ...rest } = profile;
  return {
    ...rest,
    logo:
      logo === null
        ? null
        : { assetId: logo.assetId, format: logo.format, width: logo.width, height: logo.height },
  };
}

export function brandName(label: string): string {
  return `${label} ${randomUUID().slice(0, 8)}`;
}

export function brandProfileBody(
  name: string,
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    name,
    niche: "Developer tooling",
    audience: "Backend engineers",
    tonePreset: "professional",
    palette: BRAND_PALETTE,
    headingFont: HEADING_FONT,
    bodyFont: BODY_FONT,
    defaultHashtags: ["devtools"],
    ...overrides,
  };
}

export class BrandApi {
  constructor(readonly caller: Caller) {}

  async json<Body>(response: APIResponse, status: number): Promise<Body> {
    expect(response.status(), await response.text()).toBe(status);
    return (await response.json()) as Body;
  }

  async create(body: Record<string, unknown>): Promise<APIResponse> {
    return this.caller.call("POST", "/v1/brand-profiles", body);
  }

  async createProfile(
    label: string,
    overrides: Record<string, unknown> = {},
  ): Promise<BrandProfile> {
    return this.json<BrandProfile>(
      await this.create(brandProfileBody(brandName(label), overrides)),
      201,
    );
  }

  async get(profileId: string): Promise<APIResponse> {
    return this.caller.call("GET", `/v1/brand-profiles/${profileId}`);
  }

  async profile(profileId: string): Promise<BrandProfile> {
    return this.json<BrandProfile>(await this.get(profileId), 200);
  }

  async list(): Promise<BrandProfilePage> {
    return this.json<BrandProfilePage>(
      await this.caller.call("GET", "/v1/brand-profiles?limit=50"),
      200,
    );
  }

  async update(profileId: string, changes: Record<string, unknown>): Promise<APIResponse> {
    return this.caller.call("PATCH", `/v1/brand-profiles/${profileId}`, changes);
  }

  async remove(profileId: string): Promise<APIResponse> {
    return this.caller.call("DELETE", `/v1/brand-profiles/${profileId}`);
  }

  async makeDefault(profileId: string): Promise<APIResponse> {
    return this.caller.call("POST", `/v1/brand-profiles/${profileId}/default`);
  }

  async uploadLogo(profileId: string, file: UploadPart): Promise<APIResponse> {
    return sendForm(this.caller, "PUT", `/v1/brand-profiles/${profileId}/logo`, { file });
  }

  async deleteLogo(profileId: string): Promise<APIResponse> {
    return this.caller.call("DELETE", `/v1/brand-profiles/${profileId}/logo`);
  }

  async suggestPalette(profileId: string): Promise<APIResponse> {
    return this.caller.call("POST", `/v1/brand-profiles/${profileId}/palette-suggestion`);
  }

  async checkPalette(palette: BrandPalette): Promise<APIResponse> {
    return this.caller.call("POST", "/v1/brand-profiles/palette-check", { palette });
  }

  async fonts(): Promise<BrandFont[]> {
    return (
      await this.json<{ items: BrandFont[] }>(await this.caller.call("GET", BRAND_FONTS_PATH), 200)
    ).items;
  }
}
