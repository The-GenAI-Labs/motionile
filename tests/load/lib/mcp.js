import http from "k6/http";

export const MCP_PROTOCOL_VERSION = __ENV.MCP_PROTOCOL_VERSION || "2026-07-28";

const CLIENT_INFO = { name: "motionile-k6", version: "1.0.0" };

let nextRequestId = 1;

function requestMeta() {
  return {
    "io.modelcontextprotocol/protocolVersion": MCP_PROTOCOL_VERSION,
    "io.modelcontextprotocol/clientInfo": CLIENT_INFO,
    "io.modelcontextprotocol/clientCapabilities": {},
  };
}

function lastMessage(body) {
  const frames = body
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice("data:".length).trim())
    .filter(Boolean);
  return frames.length > 0 ? frames[frames.length - 1] : "";
}

export function parseRpc(response) {
  const body = response.body || "";
  const type = response.headers["Content-Type"] || "";
  const text = type.includes("text/event-stream") ? lastMessage(body) : body;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

export function rpc(mcpUrl, apiKey, method, params, options = {}) {
  const id = nextRequestId;
  nextRequestId += 1;
  const headers = {
    Authorization: `Bearer ${apiKey}`,
    "Content-Type": "application/json",
    Accept: "application/json, text/event-stream",
    "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
    "Mcp-Method": method,
  };
  if (options.target) headers["Mcp-Name"] = options.target;
  const response = http.post(
    mcpUrl,
    JSON.stringify({ jsonrpc: "2.0", id, method, params: { _meta: requestMeta(), ...params } }),
    { headers, tags: { name: options.name || `mcp ${method}` }, timeout: options.timeout || "60s" },
  );
  return { response, message: parseRpc(response) };
}

export function listTools(mcpUrl, apiKey) {
  const { response, message } = rpc(mcpUrl, apiKey, "tools/list", {}, { name: "mcp tools/list" });
  const tools =
    message && message.result && Array.isArray(message.result.tools) ? message.result.tools : [];
  return { response, names: tools.map((tool) => tool.name) };
}

export function callTool(mcpUrl, apiKey, name, args) {
  const { response, message } = rpc(
    mcpUrl,
    apiKey,
    "tools/call",
    { name, arguments: args },
    { target: name, name: `mcp ${name}` },
  );
  const result = message && message.result ? message.result : null;
  const structured = result && result.structuredContent ? result.structuredContent : null;
  return {
    response,
    protocolError: message === null || Boolean(message.error),
    toolError: Boolean(result && result.isError),
    code: structured && typeof structured.code === "string" ? structured.code : null,
    structured,
  };
}

export function sampleStoryboard(label) {
  const narration = (topic) =>
    `${topic} keeps a copy of popular data close to the reader, ` +
    "so the next request is answered quickly without asking the slower source again.";
  return {
    version: 2,
    title: `How caching speeds up ${label}`,
    summary: "A short explainer about caching frequently used data close to where it is needed.",
    audienceLevel: "beginner",
    language: "en",
    targetDurationMs: 20000,
    aspects: ["16:9"],
    styleSkill: "minimal-dark",
    scenes: [
      {
        id: "intro",
        position: 0,
        goal: "Introduce the idea of a cache",
        narration: narration("A cache"),
        visualBrief:
          "A request travels from a browser to a server and back, then a cache box appears.",
        layoutNotes: { "16:9": "Browser on the left, server on the right, cache in the middle." },
        visualSkills: [],
        keyTerms: ["cache"],
        onScreenText: ["What is a cache?"],
        targetDurationMs: 10000,
      },
      {
        id: "hit-and-miss",
        position: 1,
        goal: "Show a cache hit and a cache miss",
        narration: narration("A cache hit"),
        visualBrief:
          "Two requests: one answered by the cache instantly, one forwarded to the server.",
        layoutNotes: { "16:9": "Split the frame into two lanes labelled hit and miss." },
        visualSkills: [],
        keyTerms: ["hit", "miss"],
        onScreenText: ["Hit: fast", "Miss: go to the source"],
        targetDurationMs: 10000,
      },
    ],
  };
}
