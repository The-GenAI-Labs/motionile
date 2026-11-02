import * as contract from "@motionile/api-contract";
import { z } from "zod";

import { FLAGGED_PAGE_SIZE } from "@/features/skills/schemas/skills.schema";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/admin/skills";

export const listFlaggedVersions = async (cursor?: string) =>
  contract.zAdminSkillsListFlaggedSkillVersionsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/flagged`, {
        authenticated: true,
        params: contract.zAdminSkillsListFlaggedSkillVersionsQuery.parse({
          cursor,
          limit: FLAGGED_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const overrideSkillVersion = async (versionId: string, reason: string) =>
  contract.zAdminSkillsOverrideSkillVersionResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/versions/${z.uuid().parse(versionId)}/override`,
        contract.zAdminSkillsOverrideSkillVersionBody.parse({ reason }),
        { authenticated: true },
      )
    ).data,
  );
