import { expect, test } from "@playwright/test";

import { Creator } from "../../support/generation.js";
import { type Problem, PublishingApi } from "../../support/publishing.js";

const INTERNAL_DETAILS = [
  "169.254",
  "meta-data",
  "forbidden",
  "OutboundRequestBlocked",
  "Traceback",
  "/etc/passwd",
  "6379",
  "could not resolve",
  "resolves to",
];

const REFUSED_BEFORE_ANY_REQUEST = [
  ["plain http", "http://blog.example.com", "site_url_not_https"],
  [
    "the cloud metadata address",
    "https://169.254.169.254/latest/meta-data/",
    "site_url_ip_literal",
  ],
  ["the metadata address over http", "http://169.254.169.254/", "site_url_not_https"],
  ["a loopback address", "https://127.0.0.1/", "site_url_ip_literal"],
  ["loopback written as a decimal number", "https://2130706433/", "site_url_ip_literal"],
  ["loopback written in hexadecimal", "https://0x7f000001/", "site_url_ip_literal"],
  ["a 10.0.0.0/8 address", "https://10.0.0.7/", "site_url_ip_literal"],
  ["a 192.168.0.0/16 address", "https://192.168.0.10/", "site_url_ip_literal"],
  ["an IPv6 loopback", "https://[::1]/", "site_url_ip_literal"],
  ["an IPv4 mapped IPv6 private address", "https://[::ffff:10.0.0.1]/", "site_url_ip_literal"],
  ["localhost", "https://localhost/", "site_url_internal_host"],
  ["a .internal name", "https://metadata.google.internal/", "site_url_internal_host"],
  ["a .local name", "https://printer.local/", "site_url_internal_host"],
  ["a single label name", "https://intranet/", "site_url_internal_host"],
  [
    "credentials ahead of a metadata host",
    "https://trusted.example.com@169.254.169.254/",
    "site_url_credentials",
  ],
  ["a username and password", "https://admin:secret@blog.example.com/", "site_url_credentials"],
  ["a non standard port", "https://blog.example.com:6379/", "site_url_port"],
  [
    "a query string aimed inward",
    "https://blog.example.com/?next=http://10.0.0.1",
    "site_url_query",
  ],
  ["a fragment", "https://blog.example.com/#http://10.0.0.1", "site_url_query"],
  ["a file URL", "file:///etc/passwd", "site_url_not_https"],
  ["a gopher URL", "gopher://10.0.0.1:6379/_INFO", "site_url_not_https"],
  ["a javascript URL", "javascript:alert(document.domain)", "site_url_not_https"],
  ["a path that climbs out of the site", "https://blog.example.com/%2e%2e/admin", "site_url_path"],
  [
    "a backslash that confuses the host",
    "https://10.0.0.1\\@blog.example.com/",
    "site_url_credentials",
  ],
] as const;

const BLOCKED_AFTER_RESOLUTION = [
  ["a name that resolves to the metadata address", "https://169.254.169.254.nip.io/"],
  ["a name that resolves to a 10.0.0.0/8 address", "https://10.0.0.7.nip.io/"],
  ["a name that resolves to loopback", "https://localtest.me/"],
  ["a name that resolves to a 192.168.0.0/16 address", "https://192.168.0.10.sslip.io/"],
] as const;

const PLATFORMS = ["wordpress", "ghost"] as const;

function credentialsFor(
  platform: (typeof PLATFORMS)[number],
  site: string,
): Record<string, string> {
  return platform === "wordpress"
    ? { site_url: site, username: "editor", application_password: "abcd efgh ijkl mnop" }
    : { site_url: site, admin_api_key: `${"a".repeat(24)}:${"b".repeat(64)}` };
}

function expectNoInternalDetails(value: unknown, site: string): void {
  const text = JSON.stringify(value);
  expect(text, "the response echoes the site address").not.toContain(site);
  for (const detail of INTERNAL_DETAILS) {
    expect(text.toLowerCase(), `the response mentions ${detail}`).not.toContain(
      detail.toLowerCase(),
    );
  }
}

test.describe.configure({ mode: "serial", timeout: 300000 });

for (const platform of PLATFORMS) {
  test.describe(`${platform} site addresses`, () => {
    let user: Creator;
    let api: PublishingApi;

    test.beforeAll(async ({ playwright }) => {
      user = await Creator.signup(await playwright.request.newContext());
      api = new PublishingApi(user);
      await api.enable([platform]);
    });

    for (const [label, site, reason] of REFUSED_BEFORE_ANY_REQUEST) {
      test(`${label} is refused as ${reason} and nothing is connected`, async () => {
        const response = await user.call("POST", "/v1/publishing/accounts", {
          platform,
          credentials: credentialsFor(platform, site),
        });
        const body = await response.text();

        expect(response.status(), body).toBe(422);
        const problem = JSON.parse(body) as Problem;
        expect(problem.code).toBe(reason);
        expectNoInternalDetails(problem, site);
      });
    }

    for (const [label, site] of BLOCKED_AFTER_RESOLUTION) {
      test(`${label} is blocked as outbound_blocked and nothing is connected`, async () => {
        const response = await user.call("POST", "/v1/publishing/accounts", {
          platform,
          credentials: credentialsFor(platform, site),
        });
        const body = await response.text();

        expect(response.status(), body).toBe(422);
        const problem = JSON.parse(body) as Problem;
        expect(problem.code).toBe("outbound_blocked");
        expectNoInternalDetails(problem, site);
      });
    }

    test("none of the hostile site addresses produced a connected account", async () => {
      expect(await api.accounts(true)).toEqual([]);
    });

    test("a public site address is accepted so the refusals above are not a blanket failure", async () => {
      const response = await user.call("POST", "/v1/publishing/accounts", {
        platform,
        credentials: credentialsFor(platform, "https://blog.example.com/"),
      });

      expect(response.status(), await response.text()).toBe(201);
      const accounts = await api.accounts();
      expect(accounts).toHaveLength(1);
      expect(JSON.stringify(accounts)).not.toContain("application_password");
    });
  });
}
