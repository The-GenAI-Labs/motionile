import { check } from "k6";
import { Counter, Rate, Trend } from "k6/metrics";

import {
  addUrlSource,
  documentText,
  fixtureOrigin,
  uploadDocument,
  waitForTerminal,
} from "../lib/knowledge.js";
import { provisionUser, signIn } from "../lib/session.js";
import { knowledgeIngestOptions, knowledgeProfile } from "../thresholds.js";

const runId = Date.now().toString(36);
const TOLERATED_URL_FAILURES = ["domain_busy"];

const ingestSeconds = new Trend("knowledge_ingest_seconds");
const unexpectedFailures = new Rate("knowledge_ingest_unexpected_failures");
const rejections = new Rate("knowledge_ingest_rejections");
const domainBusy = new Counter("knowledge_url_domain_busy");
const ready = new Counter("knowledge_sources_ready");

export const options = { ...knowledgeIngestOptions(), noCookiesReset: true };

let session = null;

export function setup() {
  const accounts = [];
  for (let index = 0; index < knowledgeProfile().ingestUsers; index += 1) {
    const { identifier, password } = provisionUser(runId, index);
    accounts.push({ identifier, password, index });
  }
  return { accounts };
}

function settle(created, kind) {
  const accepted = check(created, {
    [`${kind} source is accepted`]: (response) => response.status === 201,
  });
  rejections.add(!accepted);
  if (!accepted) return;
  const outcome = waitForTerminal(session, created.json("id"));
  const finished = outcome.source;
  if (finished === null) {
    unexpectedFailures.add(true);
    return;
  }
  ingestSeconds.add(outcome.seconds);
  if (finished.status === "ready") {
    ready.add(1);
    unexpectedFailures.add(false);
    check(finished, { "ready source has passages": (source) => source.chunkCount > 0 });
    return;
  }
  const tolerated = kind === "url" && TOLERATED_URL_FAILURES.includes(finished.errorCode);
  if (tolerated) domainBusy.add(1);
  unexpectedFailures.add(!tolerated);
}

export default function ingestBurst(data) {
  if (session === null) {
    session = signIn(data.accounts[(__VU - 1) % data.accounts.length]);
    if (session === null) return;
  }
  const label = `${runId}-${__VU}-${__ITER}`;
  settle(uploadDocument(session, `notes-${label}.md`, documentText(label)), "document");
  if (__ITER === 0) {
    settle(addUrlSource(session, `${fixtureOrigin}/dns-guide.html?load=${label}`), "url");
  }
}
