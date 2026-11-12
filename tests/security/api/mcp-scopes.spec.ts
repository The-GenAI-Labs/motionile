import { randomUUID } from "node:crypto";

import { type APIRequestContext, expect, test } from "@playwright/test";

import { BillingSession } from "../../support/billing.js";
import {
  ALL_TOOLS,
  challengeOf,
  MCP_SCOPES,
  McpClient,
  type McpScope,
  scopesExcept,
  TOOL_SCOPES,
  toolsFor,
} from "../../support/mcp.js";
import { createApiKey, revokeApiKey } from "../../support/mcp-oauth.js";

const RESOURCES_BY_SCOPE: Partial<Record<McpScope, string[]>> = {
  "skills:read": [
    "motionile://contract/runtime@1",
    "motionile://schemas/storyboard@2",
    "motionile://schemas/storyboard@3",
    "motionile://styles",
    "motionile://skills/minimal-dark",
  ],
  "catalog:read": ["motionile://topics/education/mathematics/linear-equations"],
  "videos:read": [`motionile://videos/${randomUUID()}`],
  "publishing:read": [`motionile://publications/${randomUUID()}`],
};

test.describe.configure({ mode: "serial" });

let session: BillingSession;

async function freshSession(request: APIRequestContext): Promise<BillingSession> {
  const created = new BillingSession(request);
  await created.signup();
  return created;
}

test.beforeAll(async ({ playwright }) => {
  session = await freshSession(await playwright.request.newContext());
});

test("a key with every scope lists exactly the documented tool catalogue with annotations and schemas", async ({
  request,
}) => {
  const owner = await freshSession(request);
  const created = await createApiKey(owner, MCP_SCOPES);
  try {
    const tools = await new McpClient(request, created.key).listTools();

    expect(tools.map((tool) => tool.name).sort()).toEqual(ALL_TOOLS);
    for (const tool of tools) {
      expect(tool.description ?? "", tool.name).not.toBe("");
      expect(tool.inputSchema["type"], tool.name).toBe("object");
      expect(tool.outputSchema?.["type"], tool.name).toBe("object");
      expect(typeof tool.annotations?.readOnlyHint, tool.name).toBe("boolean");
      expect(typeof tool.annotations?.destructiveHint, tool.name).toBe("boolean");
      expect(typeof tool.annotations?.idempotentHint, tool.name).toBe("boolean");
      expect(typeof tool.annotations?.openWorldHint, tool.name).toBe("boolean");
    }
  } finally {
    await revokeApiKey(owner, created.apiKey.id);
  }
});

for (const scope of MCP_SCOPES) {
  test(`every tool that needs ${scope} is hidden from and refused to a key without it`, async ({
    request,
  }) => {
    const granted = scopesExcept(scope);
    const created = await createApiKey(session, granted);
    try {
      const mcp = new McpClient(request, created.key);
      const listed = await mcp.toolNames();
      expect(listed).toEqual(toolsFor(granted));

      const guarded = ALL_TOOLS.filter((tool) => TOOL_SCOPES[tool] === scope);
      expect(guarded.length).toBeGreaterThan(0);
      for (const tool of guarded) {
        expect(listed).not.toContain(tool);
        const refused = await mcp.send("tools/call", { name: tool, arguments: {} });
        expect(refused.status, `${tool}: ${refused.body}`).toBe(403);
        expect(JSON.parse(refused.body)).toEqual({ error: "insufficient_scope" });
        expect(challengeOf(refused.headers)).toMatchObject({
          error: "insufficient_scope",
          scope,
        });
      }

      for (const uri of RESOURCES_BY_SCOPE[scope] ?? []) {
        const refused = await mcp.readResource(uri);
        expect(refused.status, `${uri}: ${refused.body}`).toBe(403);
        expect(challengeOf(refused.headers).scope).toBe(scope);
      }
    } finally {
      await revokeApiKey(session, created.apiKey.id);
    }
  });
}

test("a header that names another tool than the body is rejected before any scope is used", async ({
  request,
}) => {
  const owner = await freshSession(request);
  const created = await createApiKey(owner, ["catalog:read"]);
  try {
    const mcp = new McpClient(request, created.key);
    const smuggled = await mcp.send(
      "tools/call",
      { name: "delete_video", arguments: { videoId: randomUUID() } },
      { "Mcp-Name": "list_categories" },
    );
    expect(smuggled.status).toBe(400);
    expect(smuggled.message?.error?.code).toBe(-32020);
  } finally {
    await revokeApiKey(owner, created.apiKey.id);
  }
});
