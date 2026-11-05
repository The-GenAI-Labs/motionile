import { check, fail, sleep } from "k6";
import http from "k6/http";
import { Rate, Trend } from "k6/metrics";

import { callTool, listTools, sampleStoryboard } from "../lib/mcp.js";
import { api, origin, provisionAccount, send, signIn } from "../lib/session.js";
import { enabledLaunchScenarios, launchOptions, launchProfile } from "../thresholds.js";

const runId = Date.now().toString(36);
const mcpUrl = __ENV.MCP_URL || "";
const apiKeyPath = __ENV.MCP_API_KEY_PATH || "/v1/integrations/api-keys";
const MCP_SCOPES = ["catalog:read", "credits:read", "videos:read", "videos:create"];
const JOB_OPTIONS = { durationSeconds: 10, aspects: ["16:9"], reviewStoryboard: false };
const JOB_QUERY = "How does a content delivery network cache files?";
const MCP_MAX_CREDITS = 200;
const TERMINAL_STATUSES = ["completed", "failed", "cancelled"];
const JOB_POLL_SECONDS = 5;
const JOB_TIMEOUT_SECONDS = 1200;
const STATIC_PAGES = ["/", "/pricing", "/explore", "/about", "/contact", "/integrations/mcp"];
const SEARCH_TERMS = ["energy", "network", "market", "cell", "history"];
const APP_ACCOUNT_OFFSET = 0;
const JOB_ACCOUNT_OFFSET = 1000;
const MCP_ACCOUNT_OFFSET = 2000;

const jobSeconds = new Trend("launch_job_seconds");
const jobFailures = new Rate("launch_job_failures");
const mcpToolErrors = new Rate("launch_mcp_tool_errors");
const mcpRejections = new Rate("launch_mcp_rejections");

export const options = launchOptions();

let session = null;

function suppliedAccounts() {
  if (!__ENV.LOAD_ACCOUNTS) return null;
  const accounts = JSON.parse(__ENV.LOAD_ACCOUNTS);
  if (!Array.isArray(accounts))
    fail("LOAD_ACCOUNTS must be a JSON array of identifier and password objects");
  return accounts.map((account, index) => ({ ...account, index }));
}

function accountGroup(supplied, cursor, count, offset) {
  if (supplied === null) {
    const accounts = [];
    for (let index = 0; index < count; index += 1) {
      const provisioned = provisionAccount(runId, offset + index);
      accounts.push({
        identifier: provisioned.identifier,
        password: provisioned.password,
        index: provisioned.index,
      });
    }
    return accounts;
  }
  const accounts = supplied.slice(cursor.next, cursor.next + count);
  cursor.next += count;
  if (accounts.length < count) {
    fail(
      `LOAD_ACCOUNTS holds too few funded accounts: the launch profile needs at least ${cursor.next}`,
    );
  }
  return accounts;
}

function catalogPages() {
  const response = http.get(`${api}/v1/catalog/paths`, { tags: { name: "seed catalog paths" } });
  if (response.status !== 200) fail(`Reading the catalog paths failed with ${response.status}`);
  const paths = (response.json("items") || []).map((item) => item.path);
  const byDepth = new Map();
  for (const path of paths) {
    const depth = path.split("/").filter(Boolean).length;
    if (depth < 2) continue;
    const known = byDepth.get(depth) || [];
    if (known.length < 10) byDepth.set(depth, [...known, path]);
  }
  return [...byDepth.values()].flat();
}

function apiKeyFor(account, index) {
  const signedIn = signIn(account);
  if (signedIn === null) fail(`Signing in MCP account ${account.identifier} failed`);
  const created = send(
    signedIn,
    "POST",
    apiKeyPath,
    { name: `Launch load ${runId} ${index}`, scopes: MCP_SCOPES },
    { name: "seed api key" },
  );
  if (created.status !== 201) {
    fail(`Creating an API key failed with ${created.status}: ${created.body}`);
  }
  const body = created.json();
  const key = body.key || body.apiKey || body.secret;
  if (typeof key !== "string" || !key.startsWith("mtl_"))
    fail("The API key response carries no mtl_ key");
  return key;
}

function probeEstimate(account) {
  const signedIn = signIn(account);
  if (signedIn === null) fail(`Signing in app account ${account.identifier} failed`);
  const probe = send(
    signedIn,
    "POST",
    "/v1/jobs/estimate",
    { options: JOB_OPTIONS },
    { name: "seed estimate" },
  );
  if (probe.status !== 200) {
    fail(
      `The app account cannot estimate a video (${probe.status}): ${probe.body}. Ready a built-in voice before the run.`,
    );
  }
}

function mcpKeys(supplied, cursor, count) {
  if (__ENV.MCP_API_KEYS) {
    const keys = JSON.parse(__ENV.MCP_API_KEYS);
    if (!Array.isArray(keys) || keys.length < count) {
      fail(`MCP_API_KEYS must be a JSON array of at least ${count} API keys`);
    }
    return keys.slice(0, count);
  }
  return accountGroup(supplied, cursor, count, MCP_ACCOUNT_OFFSET).map(apiKeyFor);
}

export function setup() {
  const profile = launchProfile();
  const enabled = enabledLaunchScenarios();
  const supplied = suppliedAccounts();
  const cursor = { next: 0 };
  const data = { pages: [...STATIC_PAGES, ...catalogPages()], app: [], jobs: [], mcp: [] };
  if (enabled.includes("app")) {
    data.app = accountGroup(supplied, cursor, profile.appUsers, APP_ACCOUNT_OFFSET);
    probeEstimate(data.app[0]);
  }
  if (enabled.includes("jobs")) {
    data.jobs = accountGroup(supplied, cursor, profile.jobs, JOB_ACCOUNT_OFFSET);
  }
  if (enabled.includes("mcp")) {
    data.mcp = mcpKeys(supplied, cursor, profile.mcpPrincipals);
    const tools = listTools(mcpUrl, data.mcp[0]);
    for (const tool of ["validate_storyboard", "create_video", "get_video"]) {
      if (!tools.names.includes(tool)) {
        fail(`The MCP server at ${mcpUrl} does not list ${tool} (status ${tools.response.status})`);
      }
    }
  }
  return data;
}

function pick(items) {
  return items[Math.floor(Math.random() * items.length)];
}

function signedInSession(accounts) {
  if (session === null) session = signIn(accounts[(__VU - 1) % accounts.length]);
  return session;
}

export function browse(data) {
  const path = pick(data.pages);
  const page = http.get(`${origin}${path}`, { tags: { name: "page", kind: "page" } });
  check(page, {
    "public page is 200": (response) => response.status === 200,
    "public page is html": (response) =>
      (response.headers["Content-Type"] || "").includes("text/html"),
  });
  const tree = http.get(`${api}/v1/catalog/tree`, { tags: { name: "catalog tree", kind: "api" } });
  check(tree, { "catalog tree is 200": (response) => response.status === 200 });
  const search = http.get(`${api}/v1/catalog/search?q=${pick(SEARCH_TERMS)}`, {
    tags: { name: "catalog search", kind: "api" },
  });
  check(search, { "catalog search is 200": (response) => response.status === 200 });
  sleep(1 + Math.random() * 2);
}

function read(current, path, name) {
  const response = send(current, "GET", path, undefined, { name, tags: { kind: "read" } });
  check(response, { [`${name} is 200`]: (result) => result.status === 200 });
  return response;
}

export function app(data) {
  const current = signedInSession(data.app);
  if (current === null) return;
  read(current, "/v1/users/me", "profile");
  read(current, "/v1/users/me/preferences", "preferences");
  read(current, "/v1/credits/wallet", "wallet");
  const listed = read(current, "/v1/jobs?limit=20", "list jobs");
  read(current, "/v1/library?limit=20", "library");
  const first = listed.status === 200 ? (listed.json("items") || [])[0] : undefined;
  if (first) read(current, `/v1/jobs/${first.id}`, "job detail");
  const estimate = send(
    current,
    "POST",
    "/v1/jobs/estimate",
    { options: JOB_OPTIONS },
    { name: "estimate", tags: { kind: "estimate" } },
  );
  check(estimate, { "estimate is 200": (response) => response.status === 200 });
  sleep(1 + Math.random() * 2);
}

function waitForJob(current, jobId) {
  const started = Date.now();
  while ((Date.now() - started) / 1000 < JOB_TIMEOUT_SECONDS) {
    const response = send(current, "GET", `/v1/jobs/${jobId}`, undefined, { name: "get job" });
    const status = response.status === 200 ? response.json("status") : null;
    if (TERMINAL_STATUSES.includes(status)) return status;
    sleep(JOB_POLL_SECONDS);
  }
  return "timed_out";
}

export function jobs(data) {
  const current = signIn(data.jobs[(__VU - 1) % data.jobs.length]);
  if (current === null) {
    jobFailures.add(true);
    return;
  }
  const created = send(
    current,
    "POST",
    "/v1/jobs",
    { query: JOB_QUERY, options: JOB_OPTIONS },
    { name: "create job", headers: { "Idempotency-Key": `launch-${runId}-${__VU}` } },
  );
  const accepted = check(created, {
    "launch job is accepted": (response) => response.status === 202,
  });
  if (!accepted) {
    jobFailures.add(true);
    return;
  }
  const started = Date.now();
  const status = waitForJob(current, created.json("id"));
  jobSeconds.add((Date.now() - started) / 1000);
  const completed = check(status, { "launch job completes": (value) => value === "completed" });
  jobFailures.add(!completed);
}

function recordTool(outcome, expectation) {
  const rejected = outcome.code === "rate_limited" || outcome.response.status === 429;
  mcpRejections.add(rejected);
  if (rejected) return false;
  const ok = check(outcome, {
    [`${expectation} returns a tool result`]: (result) =>
      result.response.status === 200 && !result.protocolError,
    [`${expectation} succeeds`]: (result) => !result.toolError,
  });
  mcpToolErrors.add(!ok);
  return ok;
}

export function mcp(data) {
  const profile = launchProfile();
  const key = data.mcp[(__VU - 1) % data.mcp.length];
  for (let attempt = 0; attempt < profile.mcpValidationsPerPrincipal; attempt += 1) {
    const validated = callTool(mcpUrl, key, "validate_storyboard", {
      storyboard: sampleStoryboard(`${__VU}-${attempt}`),
      options: JOB_OPTIONS,
    });
    recordTool(validated, "validate_storyboard");
  }
  const created = callTool(mcpUrl, key, "create_video", {
    query: JOB_QUERY,
    options: JOB_OPTIONS,
    maxCredits: MCP_MAX_CREDITS,
    idempotencyKey: `launch-mcp-${runId}-${__VU}`,
  });
  if (!recordTool(created, "create_video")) return;
  const jobId = created.structured && (created.structured.jobId || created.structured.id);
  const polled = callTool(mcpUrl, key, "get_video", { videoId: jobId });
  recordTool(polled, "get_video");
}
