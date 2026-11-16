import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { type APIRequestContext, expect } from "@playwright/test";

export const MCP_URL = process.env["MCP_URL"] ?? "http://127.0.0.1:8001/mcp";
export const MCP_RESOURCE_URL = process.env["MCP_RESOURCE_URL"] ?? "https://mcp.localhost/mcp";
export const MCP_PROTOCOL_VERSION = "2026-07-28";
export const MCP_TOOL_TIMEOUT_MS = 180000;

const CLIENT_INFO = { name: "motionile-playwright", version: "1.0.0" };
const PROTOCOL_VERSION_KEY = "io.modelcontextprotocol/protocolVersion";
const CLIENT_INFO_KEY = "io.modelcontextprotocol/clientInfo";
const CLIENT_CAPABILITIES_KEY = "io.modelcontextprotocol/clientCapabilities";
const NAME_BEARING_METHODS: Readonly<Record<string, string>> = {
  "tools/call": "name",
  "prompts/get": "name",
  "resources/read": "uri",
};

export const MCP_SCOPES = [
  "catalog:read",
  "skills:read",
  "videos:read",
  "videos:create",
  "videos:manage",
  "credits:read",
  "knowledge:read",
  "knowledge:write",
  "memory:read",
  "memory:write",
  "publishing:read",
  "publishing:write",
] as const;

export type McpScope = (typeof MCP_SCOPES)[number];

export const CONSENT_SCOPE_LABELS: Readonly<Record<McpScope, string>> = {
  "catalog:read": "Browse topics",
  "skills:read": "Read styles and skills",
  "videos:read": "See your videos",
  "videos:create": "Create videos",
  "videos:manage": "Manage your videos",
  "credits:read": "See your credits",
  "knowledge:read": "See your knowledge sources",
  "knowledge:write": "Add knowledge sources",
  "memory:read": "See your memories",
  "memory:write": "Propose memories",
  "publishing:read": "See your connected accounts",
  "publishing:write": "Draft and publish posts",
};

export const TOOL_SCOPES: Readonly<Record<string, McpScope>> = {
  list_categories: "catalog:read",
  search_topics: "catalog:read",
  get_topic: "catalog:read",
  list_styles: "skills:read",
  list_formats: "skills:read",
  list_skills: "skills:read",
  get_skill: "skills:read",
  get_authoring_guide: "skills:read",
  list_brand_profiles: "skills:read",
  list_voices: "videos:read",
  get_credits: "credits:read",
  estimate: "credits:read",
  create_video: "videos:create",
  get_storyboard: "videos:read",
  update_storyboard: "videos:manage",
  regenerate_storyboard: "videos:manage",
  approve_storyboard: "videos:manage",
  validate_storyboard: "videos:create",
  validate_scenes: "videos:create",
  render_custom_video: "videos:create",
  list_videos: "videos:read",
  get_video: "videos:read",
  cancel_video: "videos:manage",
  revise_video: "videos:create",
  delete_video: "videos:manage",
  create_share_link: "videos:manage",
  revoke_share_link: "videos:manage",
  list_sources: "knowledge:read",
  get_source: "knowledge:read",
  add_source_url: "knowledge:write",
  list_memories: "memory:read",
  add_memory: "memory:write",
  list_connected_accounts: "publishing:read",
  draft_publication: "publishing:write",
  publish: "publishing:write",
  get_publication: "publishing:read",
};

export const ALL_TOOLS = Object.keys(TOOL_SCOPES).sort();

export function toolsFor(scopes: readonly string[]): string[] {
  return ALL_TOOLS.filter((tool) => scopes.includes(TOOL_SCOPES[tool] ?? ""));
}

export function scopesExcept(...excluded: McpScope[]): McpScope[] {
  return MCP_SCOPES.filter((scope) => !excluded.includes(scope));
}

export interface RpcError {
  code: number;
  message: string;
  data?: unknown;
}

export interface RpcMessage {
  jsonrpc: "2.0";
  id?: number | string | null;
  method?: string;
  params?: Record<string, unknown>;
  result?: Record<string, unknown>;
  error?: RpcError;
}

export interface RpcExchange {
  status: number;
  headers: Record<string, string>;
  body: string;
  message: RpcMessage | null;
}

export interface ToolAnnotations {
  readOnlyHint?: boolean;
  destructiveHint?: boolean;
  idempotentHint?: boolean;
  openWorldHint?: boolean;
}

export interface ToolDefinition {
  name: string;
  title?: string;
  description?: string;
  inputSchema: Record<string, unknown>;
  outputSchema?: Record<string, unknown>;
  annotations?: ToolAnnotations;
}

export interface ToolResult {
  isError: boolean;
  structured: Record<string, unknown>;
  text: string;
  raw: Record<string, unknown>;
}

export interface ToolFailure {
  code: string;
  message: string;
  nextStep?: string;
  reason?: string;
  confirmationUrl?: string;
  errors?: { field: string; message: string; code?: string }[];
  [detail: string]: unknown;
}

export interface ResourceContents {
  uri: string;
  mimeType?: string;
  text?: string;
}

export interface Challenge {
  error: string | null;
  scope: string | null;
  resourceMetadata: string | null;
}

function requestMeta(): Record<string, unknown> {
  return {
    [PROTOCOL_VERSION_KEY]: MCP_PROTOCOL_VERSION,
    [CLIENT_INFO_KEY]: CLIENT_INFO,
    [CLIENT_CAPABILITIES_KEY]: {},
  };
}

function parseJson(text: string): RpcMessage | null {
  try {
    return JSON.parse(text) as RpcMessage;
  } catch {
    return null;
  }
}

export function rpcMessageOf(body: string, contentType: string, id: number): RpcMessage | null {
  if (!contentType.includes("text/event-stream")) return parseJson(body);
  const messages = body
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => parseJson(line.slice("data:".length).trim()))
    .filter((message): message is RpcMessage => message !== null);
  return messages.find((message) => message.id === id) ?? null;
}

export function challengeOf(headers: Record<string, string>): Challenge {
  const header = headers["www-authenticate"] ?? "";
  const field = (name: string): string | null =>
    new RegExp(`${name}="([^"]*)"`).exec(header)?.[1] ?? null;
  return {
    error: field("error"),
    scope: field("scope"),
    resourceMetadata: field("resource_metadata"),
  };
}

export function textOf(result: Record<string, unknown>): string {
  const content = Array.isArray(result["content"]) ? (result["content"] as unknown[]) : [];
  return content
    .map((item) => {
      const block = item as { type?: string; text?: string };
      return block.type === "text" ? (block.text ?? "") : "";
    })
    .join("\n");
}

export class McpClient {
  private nextId = 1;

  constructor(
    private readonly request: APIRequestContext,
    private token: string,
    readonly url: string = MCP_URL,
  ) {}

  useToken(token: string): void {
    this.token = token;
  }

  async send(
    method: string,
    params: Record<string, unknown> = {},
    extra: Record<string, string> = {},
  ): Promise<RpcExchange> {
    const id = this.nextId;
    this.nextId += 1;
    const headers: Record<string, string> = {
      Authorization: `Bearer ${this.token}`,
      "Content-Type": "application/json",
      Accept: "application/json, text/event-stream",
      Connection: "close",
      "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
      "Mcp-Method": method,
    };
    const nameKey = NAME_BEARING_METHODS[method];
    const name = nameKey === undefined ? undefined : params[nameKey];
    if (typeof name === "string") headers["Mcp-Name"] = name;
    const response = await this.request.fetch(this.url, {
      method: "POST",
      headers: { ...headers, ...extra },
      data: JSON.stringify({
        jsonrpc: "2.0",
        id,
        method,
        params: { ...params, _meta: requestMeta() },
      }),
      timeout: MCP_TOOL_TIMEOUT_MS,
      maxRedirects: 0,
    });
    const body = await response.text();
    const responseHeaders = response.headers();
    return {
      status: response.status(),
      headers: responseHeaders,
      body,
      message: rpcMessageOf(body, responseHeaders["content-type"] ?? "", id),
    };
  }

  async rpc(
    method: string,
    params: Record<string, unknown> = {},
  ): Promise<Record<string, unknown>> {
    const exchange = await this.send(method, params);
    expect(exchange.status, exchange.body).toBe(200);
    expect(exchange.message?.error, exchange.body).toBeUndefined();
    const result = exchange.message?.result;
    if (result === undefined) throw new Error(`${method} returned no result: ${exchange.body}`);
    return result;
  }

  async listTools(): Promise<ToolDefinition[]> {
    const tools: ToolDefinition[] = [];
    let cursor: string | undefined;
    do {
      const result = await this.rpc("tools/list", cursor === undefined ? {} : { cursor });
      tools.push(...((result["tools"] as ToolDefinition[] | undefined) ?? []));
      const next = result["nextCursor"];
      cursor = typeof next === "string" ? next : undefined;
    } while (cursor !== undefined);
    return tools;
  }

  async toolNames(): Promise<string[]> {
    return (await this.listTools()).map((tool) => tool.name).sort();
  }

  async callTool(name: string, args: Record<string, unknown> = {}): Promise<ToolResult> {
    const result = await this.rpc("tools/call", { name, arguments: args });
    const structured = result["structuredContent"];
    return {
      isError: result["isError"] === true,
      structured:
        typeof structured === "object" && structured !== null
          ? (structured as Record<string, unknown>)
          : {},
      text: textOf(result),
      raw: result,
    };
  }

  async call<Output>(name: string, args: Record<string, unknown> = {}): Promise<Output> {
    const result = await this.callTool(name, args);
    expect(result.isError, `${name} failed: ${JSON.stringify(result.raw)}`).toBe(false);
    return result.structured as Output;
  }

  async failure(name: string, args: Record<string, unknown> = {}): Promise<ToolFailure> {
    const result = await this.callTool(name, args);
    expect(result.isError, `${name} unexpectedly succeeded: ${JSON.stringify(result.raw)}`).toBe(
      true,
    );
    return result.structured as ToolFailure;
  }

  async listResources(): Promise<{ uri: string; name: string }[]> {
    const result = await this.rpc("resources/list");
    return (result["resources"] as { uri: string; name: string }[] | undefined) ?? [];
  }

  async listResourceTemplates(): Promise<{ uriTemplate: string; name: string }[]> {
    const result = await this.rpc("resources/templates/list");
    return (
      (result["resourceTemplates"] as { uriTemplate: string; name: string }[] | undefined) ?? []
    );
  }

  async readResource(uri: string): Promise<RpcExchange> {
    return this.send("resources/read", { uri });
  }

  async listPrompts(): Promise<
    { name: string; arguments?: { name: string; required?: boolean }[] }[]
  > {
    const result = await this.rpc("prompts/list");
    return (
      (result["prompts"] as
        { name: string; arguments?: { name: string; required?: boolean }[] }[] | undefined) ?? []
    );
  }

  async getPrompt(name: string, args: Record<string, string>): Promise<Record<string, unknown>> {
    return this.rpc("prompts/get", { name, arguments: args });
  }
}

export const LISTEN_ACKNOWLEDGED = "notifications/subscriptions/acknowledged";
export const RESOURCE_UPDATED = "notifications/resources/updated";

export class ListenStream {
  readonly messages: RpcMessage[] = [];
  private buffer = "";

  private constructor(
    readonly status: number,
    private readonly controller: AbortController,
  ) {}

  static async open(
    token: string,
    uris: readonly string[],
    url: string = MCP_URL,
  ): Promise<ListenStream> {
    const controller = new AbortController();
    const response = await fetch(url, {
      method: "POST",
      signal: controller.signal,
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "application/json, text/event-stream",
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        "Mcp-Method": "subscriptions/listen",
      },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        method: "subscriptions/listen",
        params: { notifications: { resourceSubscriptions: [...uris] }, _meta: requestMeta() },
      }),
    });
    const stream = new ListenStream(response.status, controller);
    void stream.pump(response);
    return stream;
  }

  private async pump(response: Response): Promise<void> {
    const sse = (response.headers.get("content-type") ?? "").includes("text/event-stream");
    if (response.body === null) return;
    const decoder = new TextDecoder();
    try {
      for await (const chunk of response.body) {
        this.buffer += decoder.decode(chunk, { stream: true });
        if (sse) this.drain();
      }
    } catch {
      return;
    }
    if (!sse) {
      const message = parseJson(this.buffer);
      if (message !== null) this.messages.push(message);
    }
  }

  private drain(): void {
    const lines = this.buffer.split(/\r?\n/);
    this.buffer = lines.pop() ?? "";
    for (const line of lines) {
      if (!line.startsWith("data:")) continue;
      const message = parseJson(line.slice("data:".length).trim());
      if (message !== null) this.messages.push(message);
    }
  }

  async first(predicate: (message: RpcMessage) => boolean, timeout = 30000): Promise<RpcMessage> {
    let found: RpcMessage | undefined;
    await expect
      .poll(
        () => {
          found = this.messages.find(predicate);
          return found !== undefined;
        },
        { timeout, intervals: [100, 250, 500] },
      )
      .toBe(true);
    if (found === undefined) throw new Error("The listen stream never sent the expected message");
    return found;
  }

  async opened(timeout = 30000): Promise<RpcMessage> {
    return this.first(
      (message) => message.method === LISTEN_ACKNOWLEDGED || message.error !== undefined,
      timeout,
    );
  }

  updates(): RpcMessage[] {
    return this.messages.filter((message) => message.method === RESOURCE_UPDATED);
  }

  close(): void {
    this.controller.abort();
  }
}

export async function pollTool<Output>(
  client: McpClient,
  name: string,
  args: Record<string, unknown>,
  done: (output: Output) => boolean,
  timeout: number,
): Promise<Output> {
  let latest: Output | undefined;
  try {
    await expect
      .poll(
        async () => {
          latest = await client.call<Output>(name, args);
          return done(latest);
        },
        { timeout, intervals: [1000, 2000, 5000] },
      )
      .toBe(true);
  } catch (error) {
    throw new Error(`${name} never reached the expected state: ${JSON.stringify(latest)}`, {
      cause: error,
    });
  }
  if (latest === undefined) throw new Error(`${name} was never called`);
  return latest;
}

const SCENE_FIXTURE = fileURLToPath(
  new URL("../../apps/server/tests/fixtures/llm/scene/default.json", import.meta.url),
);
const SCENE_ID_PLACEHOLDER = "{{sceneId}}";

export interface StoryboardDocument {
  targetDurationMs: number;
  aspects: string[];
  scenes: { id: string; goal: string; narration: string; [field: string]: unknown }[];
  [field: string]: unknown;
}

const STORYBOARD_V3_FIELDS = new Set(["videoType", "claims", "brandProfileId"]);
const SCENE_V3_FIELDS = new Set(["mediaRequests"]);

function without<T extends Record<string, unknown>>(record: T, fields: Set<string>): T {
  return Object.fromEntries(Object.entries(record).filter(([key]) => !fields.has(key))) as T;
}

export function authoredStoryboard(storyboard: StoryboardDocument): StoryboardDocument {
  return {
    ...without(storyboard, STORYBOARD_V3_FIELDS),
    version: 2,
    scenes: storyboard.scenes.map((scene) => without(scene, SCENE_V3_FIELDS)),
  };
}

export function sceneModulesFor(storyboard: StoryboardDocument): Record<string, unknown>[] {
  const template = readFileSync(SCENE_FIXTURE, "utf8");
  return storyboard.scenes.map(
    (scene) =>
      JSON.parse(template.split(SCENE_ID_PLACEHOLDER).join(scene.id)) as Record<string, unknown>,
  );
}
