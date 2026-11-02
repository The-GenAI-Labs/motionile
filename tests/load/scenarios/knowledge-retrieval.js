import { check, sleep } from "k6";
import { Rate, Trend } from "k6/metrics";

import { provisionUser, send, signIn } from "../lib/session.js";
import { knowledgeProfile, knowledgeRetrievalOptions } from "../thresholds.js";

const runId = Date.now().toString(36);
const SEED_TIMEOUT = "600s";
const ITERATION_PAUSE_SECONDS = 0.1;
const QUERIES = [
  "how do rivers and tides interact",
  "what do engines and gears have in common",
  "explain markets and prices for planets",
  "enzymes proteins and climate signals",
  "bridges cables storms and circuits",
  "planets orbits and the movement of rivers",
  "how are markets related to storms",
  "circuits signals and engines",
];

const retrievalServerMs = new Trend("retrieval_server_ms", true);
const retrievalErrors = new Rate("retrieval_errors");

export const options = { ...knowledgeRetrievalOptions(), noCookiesReset: true };

let session = null;

export function setup() {
  const profile = knowledgeProfile();
  const accounts = [];
  for (let index = 0; index < profile.retrievalUsers; index += 1) {
    const account = provisionUser(runId, index);
    const seeded = send(
      account.session,
      "POST",
      "/v1/_test/knowledge/seed",
      { sourceCount: profile.sourcesPerUser, chunksPerSource: profile.chunksPerSource },
      { name: "seed corpus", timeout: SEED_TIMEOUT },
    );
    if (seeded.status !== 201) {
      throw new Error(`Seeding the corpus failed with ${seeded.status}: ${seeded.body}`);
    }
    accounts.push({
      identifier: account.identifier,
      password: account.password,
      index,
      sourceIds: seeded.json("sourceIds"),
    });
  }
  return { accounts };
}

export default function retrieval(data) {
  const account = data.accounts[(__VU - 1) % data.accounts.length];
  if (session === null) {
    session = signIn(account);
    if (session === null) return;
  }
  const query = QUERIES[(__VU + __ITER) % QUERIES.length];
  const response = send(
    session,
    "POST",
    "/v1/_test/knowledge/retrieve",
    { sourceIds: account.sourceIds, query },
    { name: "retrieve" },
  );
  const ok = check(response, {
    "retrieval succeeds": (result) => result.status === 200,
    "retrieval finds passages of the user": (result) => result.json("passageCount") > 0,
  });
  retrievalErrors.add(!ok);
  if (response.status === 200) retrievalServerMs.add(response.json("elapsedMs"));
  sleep(ITERATION_PAUSE_SECONDS);
}
