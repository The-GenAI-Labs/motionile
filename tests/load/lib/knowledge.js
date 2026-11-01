import { sleep } from "k6";
import http from "k6/http";

import { api, headersOf, remember, send } from "./session.js";

export const fixtureOrigin = __ENV.KNOWLEDGE_FIXTURE_ORIGIN || "http://127.0.0.1:8765";

const TERMINAL_STATUSES = ["ready", "failed"];
const POLL_PAUSE_SECONDS = 1;
const WAIT_LIMIT_SECONDS = 180;
const UPLOAD_TIMEOUT = "60s";

export function documentText(label) {
  return [
    `# Load notes ${label}`,
    "",
    `Binary search finds a target in a sorted array by halving the range, and the ${label} variant`,
    "keeps the same logarithmic running time while touching fewer elements in memory.",
    "",
    "## Hash maps",
    "",
    "A hash map places keys in buckets chosen by a hash function and resolves collisions by",
    `chaining entries in the same bucket, which is why the ${label} lookups stay fast.`,
    "",
    "## Resizing",
    "",
    "When the load factor passes a threshold the table doubles its buckets and places every entry",
    "again so that the average bucket length stays small as the data grows.",
  ].join("\n");
}

export function uploadDocument(session, name, text) {
  const headers = headersOf(session);
  Reflect.deleteProperty(headers, "Content-Type");
  const response = http.post(
    `${api}/v1/knowledge/sources/uploads`,
    { file: http.file(text, name, "text/markdown") },
    { headers, redirects: 0, timeout: UPLOAD_TIMEOUT, tags: { name: "upload source" } },
  );
  remember(session, response);
  return response;
}

export function addUrlSource(session, url) {
  return send(session, "POST", "/v1/knowledge/sources/urls", { url }, { name: "add url source" });
}

export function readSource(session, id) {
  return send(session, "GET", `/v1/knowledge/sources/${id}`, undefined, { name: "get source" });
}

export function waitForTerminal(session, id) {
  const started = Date.now();
  for (;;) {
    const response = readSource(session, id);
    if (response.status === 200 && TERMINAL_STATUSES.includes(response.json("status"))) {
      return { source: response.json(), seconds: (Date.now() - started) / 1000 };
    }
    if ((Date.now() - started) / 1000 > WAIT_LIMIT_SECONDS) {
      return { source: null, seconds: (Date.now() - started) / 1000 };
    }
    sleep(POLL_PAUSE_SECONDS);
  }
}
