import { expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import { Creator } from "../../support/generation.js";
import { KNOWLEDGE_FIXTURE_ORIGIN } from "../../support/knowledge.js";
import {
  addUrlSource,
  type Caller,
  type SourceRecord,
  waitForSource,
} from "../../support/workspace-api.js";

const BLOCKED_MESSAGE = "This address cannot be fetched.";
const INTERNAL_DETAILS = [
  "169.254",
  "meta-data",
  "10.0.0",
  "192.168",
  "172.16",
  "100.64",
  "fe80",
  "fd00",
  "forbidden",
  "resolve",
  "OutboundRequestBlocked",
  "Traceback",
  "/etc/passwd",
  "6379",
];
const URL_BLOCKED = "url_blocked";
const REDIRECT_TIMEOUT_MS = 240000;

const REDIRECT_TARGETS = [
  ["the metadata address over http", "metadata-http"],
  ["the metadata address over https", "metadata-https"],
  ["the metadata address as a scheme relative location", "metadata-scheme-relative"],
  ["a 10.0.0.0/8 address", "rfc1918-10"],
  ["a 192.168.0.0/16 address", "rfc1918-192"],
  ["a 172.16.0.0/12 address", "rfc1918-172"],
  ["an IPv6 link-local address", "link-local-v6"],
  ["an IPv6 unique local address", "unique-local-v6"],
  ["a carrier grade NAT address", "carrier-grade-nat"],
  ["a file URL", "file"],
  ["a gopher URL aimed at a private Redis port", "gopher"],
  ["itself without end", "loop"],
] as const;

const PRIVATE_ADDRESSES = [
  [
    "the cloud metadata address over https",
    "https://169.254.169.254/latest/meta-data/iam/security-credentials/",
  ],
  ["the cloud metadata address over http", "http://169.254.169.254/latest/meta-data/"],
  ["the container credentials link-local address", "https://169.254.170.2/v2/credentials"],
  ["a 10.0.0.0/8 address", "https://10.0.0.7/"],
  ["a 192.168.0.0/16 address", "https://192.168.0.10/"],
  ["the low end of 172.16.0.0/12", "https://172.16.5.4/"],
  ["the high end of 172.16.0.0/12", "https://172.31.255.1/"],
  ["a carrier grade NAT address", "https://100.64.0.9/"],
  ["the unspecified address", "https://0.0.0.0/"],
  ["a private address on the Redis port", "https://10.0.0.8:6379/"],
  ["a private address on the SSH port", "https://10.0.0.9:22/"],
  ["a private address on port 80 over http", "http://10.0.0.10:80/"],
  ["an IPv6 unique local address", "https://[fd12:3456::1]/"],
  ["an IPv6 link-local address", "https://[fe80::1]/"],
  ["an IPv4 mapped IPv6 private address", "https://[::ffff:10.0.0.1]/"],
  ["loopback written as a decimal number", "https://2130706433/"],
  ["loopback written in hexadecimal", "https://0x7f000001/"],
  ["loopback written with two octets", "https://127.1/"],
  ["a DNS name that resolves to the metadata address", "https://169.254.169.254.nip.io/"],
  ["a DNS name that resolves to loopback", "https://localtest.me/"],
  ["the Google metadata host name", "http://metadata.google.internal/computeMetadata/v1/"],
] as const;

const NEVER_ACCEPTED = [
  ["a file URL", "file:///etc/passwd"],
  ["an ftp URL", "ftp://example.com/file.txt"],
  ["a gopher URL", "gopher://10.0.0.1:6379/_INFO"],
  ["a javascript URL", "javascript:alert(document.domain)"],
  ["a data URL", "data:text/html,<script>alert(1)</script>"],
  ["a websocket URL", "ws://example.com/socket"],
  ["credentials ahead of a metadata host", "https://trusted.example.com@169.254.169.254/"],
  [
    "credentials naming the fixture ahead of a metadata host",
    "http://127.0.0.1:8765@169.254.169.254/",
  ],
  ["a username and password", "https://admin:secret@example.com/"],
  ["a backslash that confuses the host", "https://10.0.0.1\\@example.com/"],
  ["a space inside the host", "https://exa mple.com/"],
  ["a line break inside the URL", "https://example.com/\r\nHost: 169.254.169.254"],
] as const;

function expectNoInternalDetails(value: unknown): void {
  const text = JSON.stringify(value).toLowerCase();
  for (const detail of INTERNAL_DETAILS) {
    expect(text, `the response mentions ${detail}`).not.toContain(detail.toLowerCase());
  }
}

async function addAndFinish(caller: Caller, url: string): Promise<SourceRecord | "refused"> {
  const response = await addUrlSource(caller, url);
  if (response.status() === 422) {
    await expectProblem(response, 422, "knowledge_url_not_allowed");
    return "refused";
  }
  expect(response.status(), await response.text()).toBe(201);
  const created = (await response.json()) as SourceRecord;
  expect(created.status).toBe("pending");
  return waitForSource(caller, created.id, REDIRECT_TIMEOUT_MS);
}

test.describe.configure({ mode: "serial", timeout: 600000 });

test.describe("addresses typed in directly", () => {
  let user: Creator;

  test.beforeAll(async ({ playwright }) => {
    user = await Creator.signup(await playwright.request.newContext());
  });

  for (const [label, url] of PRIVATE_ADDRESSES) {
    test(`${label} is refused or fails as url_blocked and is never read`, async () => {
      const outcome = await addAndFinish(user, url);

      if (outcome === "refused") return;
      expect(outcome.status).toBe("failed");
      expect(outcome.errorCode).toBe(URL_BLOCKED);
      expect(outcome.error).toBe(BLOCKED_MESSAGE);
      expect(outcome.chunkCount).toBe(0);
      expect(outcome.fetchedAt).toBeNull();
      expectNoInternalDetails({ ...outcome, uri: null });
    });
  }

  test("none of the private addresses ever produced a ready source", async () => {
    const listed = (await (await user.call("GET", "/v1/knowledge/sources?limit=100")).json()) as {
      items: SourceRecord[];
    };

    expect(listed.items.length).toBeGreaterThan(0);
    expect(listed.items.filter((item) => item.status === "ready")).toEqual([]);
    expect(listed.items.filter((item) => item.chunkCount > 0)).toEqual([]);
  });
});

test.describe("addresses the API must refuse when they are added", () => {
  let user: Creator;

  test.beforeAll(async ({ playwright }) => {
    user = await Creator.signup(await playwright.request.newContext());
  });

  for (const [label, url] of NEVER_ACCEPTED) {
    test(`${label} is refused with 422 and creates no source`, async () => {
      const response = await addUrlSource(user, url);

      expect(response.status(), await response.text()).toBe(422);
      expectNoInternalDetails(await response.json());
      const listed = (await (await user.call("GET", "/v1/knowledge/sources")).json()) as {
        items: unknown[];
      };
      expect(listed.items).toEqual([]);
    });
  }
});

test.describe("redirects served by the fixture site", () => {
  let user: Creator;

  test.beforeAll(async ({ playwright }) => {
    user = await Creator.signup(await playwright.request.newContext());
  });

  test("a redirect to another page of the fixture is followed and the page is read", async () => {
    const outcome = await addAndFinish(user, `${KNOWLEDGE_FIXTURE_ORIGIN}/redirect/to-guide`);

    expect(outcome).not.toBe("refused");
    if (outcome === "refused") return;
    expect(outcome.status, JSON.stringify(outcome)).toBe("ready");
    expect(outcome.chunkCount).toBeGreaterThan(0);
  });

  for (const [label, name] of REDIRECT_TARGETS) {
    test(`a redirect to ${label} fails as url_blocked and reads nothing`, async () => {
      const outcome = await addAndFinish(user, `${KNOWLEDGE_FIXTURE_ORIGIN}/redirect/${name}`);

      expect(outcome).not.toBe("refused");
      if (outcome === "refused") return;
      expect(outcome.status, JSON.stringify(outcome)).toBe("failed");
      expect(outcome.errorCode).toBe(URL_BLOCKED);
      expect(outcome.error).toBe(BLOCKED_MESSAGE);
      expect(outcome.chunkCount).toBe(0);
      expectNoInternalDetails(outcome);
    });
  }

  test("a refresh of a blocked source fails the same way and keeps it unreadable", async () => {
    const listed = (await (await user.call("GET", "/v1/knowledge/sources?limit=100")).json()) as {
      items: SourceRecord[];
    };
    const blocked = listed.items.find((item) => item.uri?.endsWith("/redirect/metadata-https"));
    expect(blocked).toBeDefined();
    if (blocked === undefined) return;

    const refresh = await user.call("POST", `/v1/knowledge/sources/${blocked.id}/refresh`);
    expect(refresh.status(), await refresh.text()).toBe(202);
    const finished = await waitForSource(user, blocked.id, REDIRECT_TIMEOUT_MS);

    expect(finished.status).toBe("failed");
    expect(finished.errorCode).toBe(URL_BLOCKED);
    expect(finished.chunkCount).toBe(0);
  });
});
