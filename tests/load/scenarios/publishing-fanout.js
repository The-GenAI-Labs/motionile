import { check, sleep } from "k6";
import { Counter, Rate, Trend } from "k6/metrics";

import { provisionAccount, send } from "../lib/session.js";
import { publishingFanoutOptions, publishingProfile } from "../thresholds.js";

const runId = Date.now().toString(36);
const PUBLICATION_SIZE = 20;
const POLL_PAUSE_SECONDS = 2;
const READ_PAUSE_SECONDS = 0.2;
const SETUP_SECONDS_ALLOWED = 600;
const FAKE_HOST = "https://fake-platform.example/";
const TERMINAL = new Set(["published", "failed", "cancelled"]);

const SETTINGS = {
  youtube: { privacy_status: "private", made_for_kids: false, category_id: "27" },
  x: {},
  linkedin: { visibility: "PUBLIC" },
  tiktok: {
    privacy_level: "SELF_ONLY",
    disable_comment: false,
    disable_duet: false,
    disable_stitch: false,
    brand_content_toggle: false,
    brand_organic_toggle: false,
  },
  threads: {},
};

const fanoutSeconds = new Trend("publishing_fanout_seconds");
const unexpectedFailures = new Counter("publishing_unexpected_target_failures");
const limitViolations = new Counter("publishing_limit_violations");
const throttledTargets = new Counter("publishing_throttled_targets");
const fanoutErrors = new Rate("publishing_fanout_errors");

export const options = publishingFanoutOptions();

function expectStatus(response, status, label) {
  if (response.status !== status) {
    throw new Error(`${label} answered ${response.status}: ${response.body}`);
  }
  return response;
}

function targetOf(platform, accountId) {
  return {
    accountId,
    title: `Load test on ${platform}`,
    caption: `Fan-out ${runId}`,
    hashtags: ["load"],
    settings: SETTINGS[platform],
  };
}

function seedAccounts(session, plan) {
  const accounts = [];
  for (const { platform, accounts: count } of plan) {
    for (let index = 0; index < count; index += 1) {
      const seeded = expectStatus(
        send(
          session,
          "POST",
          "/v1/_test/publishing/accounts",
          { platform, handle: `@load_${platform}_${index}` },
          { name: "seed account" },
        ),
        201,
        "Seeding an account",
      );
      accounts.push({ platform, accountId: seeded.json("id") });
    }
  }
  return accounts;
}

export function setup() {
  const profile = publishingProfile();
  const owner = provisionAccount(runId, 0);
  const session = owner.session;
  for (const { platforms, limit } of profile.limits) {
    expectStatus(
      send(
        session,
        "POST",
        "/v1/_test/publishing/platforms",
        { platforms, rateLimitPerHour: limit },
        { name: "enable platforms" },
      ),
      200,
      "Enabling platforms",
    );
  }
  const accounts = seedAccounts(session, profile.plan);
  const seededJob = expectStatus(
    send(
      session,
      "POST",
      "/v1/_test/publishing/jobs",
      { aspects: ["16:9", "9:16", "1:1"] },
      { name: "seed job" },
    ),
    201,
    "Seeding the job",
  );
  const jobId = seededJob.json("jobId");

  const publications = [];
  for (let offset = 0; offset < accounts.length; offset += PUBLICATION_SIZE) {
    const chunk = accounts.slice(offset, offset + PUBLICATION_SIZE);
    const created = expectStatus(
      send(
        session,
        "POST",
        "/v1/publications",
        { jobId, targets: chunk.map((item) => targetOf(item.platform, item.accountId)) },
        { name: "create publication" },
      ),
      201,
      "Creating a publication",
    );
    publications.push(created.json("id"));
  }

  const startedAt = Date.now();
  for (const [index, id] of publications.entries()) {
    expectStatus(
      send(session, "POST", `/v1/publications/${id}/publish`, undefined, {
        name: "publish",
        headers: { "Idempotency-Key": `fanout-${runId}-${index}` },
      }),
      202,
      "Publishing",
    );
  }
  return {
    session,
    publications,
    startedAt,
    accounts,
    limits: profile.limits,
    expectedThrottled: profile.expectedThrottled,
  };
}

function targetsOf(data) {
  const targets = [];
  for (const id of data.publications) {
    const response = send(data.session, "GET", `/v1/publications/${id}`, undefined, {
      name: "get publication",
    });
    if (response.status !== 200) return null;
    targets.push(...response.json("targets"));
  }
  return targets;
}

function limitOf(data, platform) {
  const found = data.limits.find((item) => item.platforms.includes(platform));
  return found === undefined ? 0 : found.limit;
}

export function fanout(data) {
  const deadline = Date.now() + SETUP_SECONDS_ALLOWED * 1000;
  let targets = targetsOf(data);
  const settled = () =>
    targets !== null &&
    targets.every(
      (target) =>
        TERMINAL.has(target.status) || (target.status === "pending" && target.nextAttemptAt),
    );
  while (!settled() && Date.now() < deadline) {
    sleep(POLL_PAUSE_SECONDS);
    targets = targetsOf(data);
  }
  fanoutSeconds.add((Date.now() - data.startedAt) / 1000);

  const completed = check(targets, {
    "every target was read": (items) => items !== null && items.length === data.accounts.length,
    "every target settled before the deadline": () => settled(),
  });
  fanoutErrors.add(!completed);
  if (targets === null) return;

  const throttled = targets.filter((target) => target.status === "pending" && target.nextAttemptAt);
  const failed = targets.filter(
    (target) => target.status === "failed" || target.status === "unknown",
  );
  throttledTargets.add(throttled.length);
  unexpectedFailures.add(failed.length);
  check(throttled, {
    "only the targets above a platform limit wait for the next window": (items) =>
      items.length === data.expectedThrottled,
  });
  check(targets, {
    "every other target was published with a live link": (items) =>
      items
        .filter((target) => target.status === "published")
        .every((target) => String(target.externalUrl).startsWith(FAKE_HOST)),
  });

  for (const platform of new Set(data.accounts.map((item) => item.platform))) {
    let published = 0;
    for (const item of data.accounts.filter((entry) => entry.platform === platform)) {
      const calls = send(
        data.session,
        "GET",
        `/v1/_test/publishing/calls?platform=${platform}&accountId=${item.accountId}`,
        undefined,
        { name: "read calls" },
      ).json("calls");
      published += calls.filter((call) => call.stage === "publish" && !call.failed).length;
    }
    if (published > limitOf(data, platform))
      limitViolations.add(published - limitOf(data, platform));
    check(published, {
      [`${platform} never published more than its hourly limit`]: (count) =>
        count <= limitOf(data, platform),
    });
  }
}

export function readers(data) {
  const id = data.publications[(__VU + __ITER) % data.publications.length];
  const response = send(data.session, "GET", `/v1/publications/${id}`, undefined, {
    name: "get publication",
  });
  check(response, {
    "a publication can be read during the fan-out": (item) => item.status === 200,
  });
  sleep(READ_PAUSE_SECONDS);
}
