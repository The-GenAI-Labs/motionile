export const smokeThresholds = {
  http_req_duration: ["p(95)<300"],
  http_req_failed: ["rate<0.01"],
  checks: ["rate>0.99"],
};

export const jobsThresholds = {
  "http_req_duration{name:create job}": ["p(95)<500"],
  "http_req_duration{name:replay create job}": ["p(95)<400"],
  "http_req_duration{name:get job}": ["p(95)<300"],
  "http_req_duration{name:list jobs}": ["p(95)<300"],
  "http_req_duration{name:cancel job}": ["p(95)<500"],
  "http_req_duration{name:replay job events}": ["p(95)<1000"],
  stream_first_byte_ms: ["p(95)<1000"],
  stream_open_errors: ["rate<0.01"],
  job_flow_errors: ["rate<0.01"],
  job_rejections: ["rate<0.05"],
  checks: ["rate>0.99"],
};

export const knowledgeIngestThresholds = {
  "http_req_duration{name:upload source}": ["p(95)<2000"],
  "http_req_duration{name:add url source}": ["p(95)<500"],
  "http_req_duration{name:get source}": ["p(95)<300"],
  knowledge_ingest_seconds: ["p(95)<60"],
  knowledge_ingest_unexpected_failures: ["rate<0.01"],
  knowledge_ingest_rejections: ["rate<0.05"],
  checks: ["rate>0.99"],
};

export const knowledgeRetrievalThresholds = {
  "http_req_duration{name:retrieve}": ["p(95)<150"],
  retrieval_server_ms: ["p(95)<150"],
  retrieval_errors: ["rate<0.01"],
  checks: ["rate>0.99"],
};

export const publishingFanoutThresholds = {
  "http_req_duration{name:publish}": ["p(95)<1500"],
  "http_req_duration{name:get publication}": ["p(95)<500"],
  "http_req_duration{name:create publication}": ["p(95)<1500"],
  publishing_fanout_seconds: ["max<240"],
  publishing_unexpected_target_failures: ["count==0"],
  publishing_limit_violations: ["count==0"],
  publishing_fanout_errors: ["rate==0"],
  checks: ["rate>0.99"],
};

const SMOKE_VIRTUAL_USERS = 5;
const FULL_PEAK_VIRTUAL_USERS = 50;

const profiles = {
  smoke: { vus: SMOKE_VIRTUAL_USERS, duration: "30s" },
  full: {
    stages: [
      { duration: "2m", target: 25 },
      { duration: "5m", target: FULL_PEAK_VIRTUAL_USERS },
      { duration: "2m", target: 0 },
    ],
  },
};

function selectedProfile() {
  const name = __ENV.LOAD_PROFILE || "smoke";
  const profile = profiles[name];
  if (!profile) {
    throw new Error(`Unknown LOAD_PROFILE ${name}; use one of ${Object.keys(profiles).join(", ")}`);
  }
  return profile;
}

export function loadOptions() {
  return { ...selectedProfile(), thresholds: smokeThresholds };
}

export function jobsLoadOptions() {
  return { ...selectedProfile(), thresholds: jobsThresholds, setupTimeout: "900s" };
}

const knowledgeProfiles = {
  smoke: {
    ingestUsers: 5,
    documentsPerUser: 2,
    retrievalUsers: 4,
    sourcesPerUser: 5,
    chunksPerSource: 200,
  },
  full: {
    ingestUsers: 40,
    documentsPerUser: 5,
    retrievalUsers: 20,
    sourcesPerUser: 10,
    chunksPerSource: 500,
  },
};

const INGEST_MAX_DURATION = "15m";
const KNOWLEDGE_SETUP_TIMEOUT = "3600s";

export function knowledgeProfile() {
  const name = __ENV.LOAD_PROFILE || "smoke";
  const profile = knowledgeProfiles[name];
  if (!profile) {
    throw new Error(
      `Unknown LOAD_PROFILE ${name}; use one of ${Object.keys(knowledgeProfiles).join(", ")}`,
    );
  }
  return profile;
}

export function knowledgeIngestOptions() {
  const profile = knowledgeProfile();
  return {
    scenarios: {
      burst: {
        executor: "per-vu-iterations",
        vus: profile.ingestUsers,
        iterations: profile.documentsPerUser,
        maxDuration: INGEST_MAX_DURATION,
      },
    },
    thresholds: knowledgeIngestThresholds,
    setupTimeout: KNOWLEDGE_SETUP_TIMEOUT,
  };
}

export function knowledgeRetrievalOptions() {
  return {
    ...selectedProfile(),
    thresholds: knowledgeRetrievalThresholds,
    setupTimeout: KNOWLEDGE_SETUP_TIMEOUT,
  };
}

export function peakVirtualUsers() {
  const profile = selectedProfile();
  return profile.stages ? FULL_PEAK_VIRTUAL_USERS : profile.vus;
}

const FANOUT_SETUP_TIMEOUT = "900s";
const FANOUT_MAX_DURATION = "15m";
const STRICT_PLATFORM_LIMIT = 9;
const STRICT_PLATFORMS = ["youtube", "x", "linkedin", "tiktok"];
const THROTTLED_PLATFORM_LIMIT = 12;
const THROTTLED_PLATFORM_ACCOUNTS = 14;

const publishingProfiles = {
  smoke: { readers: 3, readDuration: "60s" },
  full: { readers: 20, readDuration: "180s" },
};

export function publishingProfile() {
  const name = __ENV.LOAD_PROFILE || "smoke";
  const profile = publishingProfiles[name];
  if (!profile) {
    throw new Error(
      `Unknown LOAD_PROFILE ${name}; use one of ${Object.keys(publishingProfiles).join(", ")}`,
    );
  }
  return {
    ...profile,
    limits: [
      { platforms: STRICT_PLATFORMS, limit: STRICT_PLATFORM_LIMIT },
      { platforms: ["threads"], limit: THROTTLED_PLATFORM_LIMIT },
    ],
    plan: [
      ...STRICT_PLATFORMS.map((platform) => ({ platform, accounts: STRICT_PLATFORM_LIMIT })),
      { platform: "threads", accounts: THROTTLED_PLATFORM_ACCOUNTS },
    ],
    expectedThrottled: THROTTLED_PLATFORM_ACCOUNTS - THROTTLED_PLATFORM_LIMIT,
  };
}

export function publishingFanoutOptions() {
  const profile = publishingProfile();
  return {
    scenarios: {
      fanout: {
        executor: "shared-iterations",
        vus: 1,
        iterations: 1,
        maxDuration: FANOUT_MAX_DURATION,
        exec: "fanout",
      },
      readers: {
        executor: "constant-vus",
        vus: profile.readers,
        duration: profile.readDuration,
        exec: "readers",
      },
    },
    thresholds: publishingFanoutThresholds,
    setupTimeout: FANOUT_SETUP_TIMEOUT,
    noCookiesReset: true,
  };
}
