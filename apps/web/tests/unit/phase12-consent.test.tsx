import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { buildHeaderRules } from "@/config/security-headers";
import { ConsentScreen } from "@/features/oauth-consent/components/consent-screen";
import {
  consentErrorMessage,
  initialConsentValues,
  isSafeClientRedirect,
} from "@/features/oauth-consent/schemas/oauth-consent.schema";
import type { ConsentRequest } from "@/features/oauth-consent/types/oauth-consent.types";
import { ApiError } from "@/lib/api/api-error";

import { consentRequest, GRANT_ID, REQUEST_ID } from "./phase12-fixtures";
import { renderWithQuery } from "./render-with-query";

const consentApi = vi.hoisted(() => ({
  readConsentRequest: vi.fn(),
  approveConsentRequest: vi.fn(),
  denyConsentRequest: vi.fn(),
}));
const navigation = vi.hoisted(() => ({ leaveForClient: vi.fn() }));

vi.mock("@/features/oauth-consent/api/oauth-consent.api", () => consentApi);
vi.mock("@/features/oauth-consent/navigate", () => navigation);

const asRequest = (value: unknown) => value as ConsentRequest;

beforeEach(() => {
  vi.clearAllMocks();
  consentApi.readConsentRequest.mockResolvedValue(consentRequest());
});

const permissionsGroup = async () =>
  screen.findByRole("group", { name: "Test assistant asks to:" });

describe("OAuth consent screen", () => {
  it("shows the client hosts and warns about unverified and local clients", async () => {
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Connect Test assistant to Motionile" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("note", { name: "Unverified app" })).toHaveTextContent(
      "Motionile has not verified this app.",
    );
    expect(screen.getByRole("note", { name: "App on this device" })).toBeInTheDocument();
    expect(screen.getAllByText("127.0.0.1").length).toBeGreaterThan(0);
  });

  it("shows a verified badge for a verified client", async () => {
    consentApi.readConsentRequest.mockResolvedValue(
      consentRequest({
        client: { ...consentRequest().client, verified: true, localhostOnly: false },
      }),
    );
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    expect(await screen.findByText("Verified by Motionile")).toBeInTheDocument();
    expect(screen.queryByRole("note", { name: "Unverified app" })).not.toBeInTheDocument();
  });

  it("approves only the permissions left ticked and the chosen limit", async () => {
    const user = userEvent.setup();
    consentApi.approveConsentRequest.mockResolvedValue({
      redirectUrl: "http://127.0.0.1/callback?code=abc&state=xyz",
    });
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    const group = await permissionsGroup();
    expect(within(group).getByText("Spends credits")).toBeInTheDocument();
    await user.click(within(group).getByRole("checkbox", { name: "Create videos" }));
    const limit = screen.getByRole("spinbutton", { name: "Daily credit limit" });
    expect(limit).toHaveValue(200);
    await user.clear(limit);
    await user.type(limit, "75");
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(consentApi.approveConsentRequest).toHaveBeenCalledWith(REQUEST_ID, {
        scopes: ["catalog:read"],
        dailyCreditLimit: 75,
      });
    });
    expect(navigation.leaveForClient).toHaveBeenCalledWith(
      "http://127.0.0.1/callback?code=abc&state=xyz",
    );
    expect(screen.getByRole("status")).toHaveTextContent("Returning you to Test assistant");
  });

  it("keeps at least one permission", async () => {
    const user = userEvent.setup();
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    const group = await permissionsGroup();
    await user.click(within(group).getByRole("checkbox", { name: "Browse the catalog" }));
    await user.click(within(group).getByRole("checkbox", { name: "Create videos" }));
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(
      await screen.findByText("Keep at least one permission, or deny the connection."),
    ).toBeInTheDocument();
    expect(consentApi.approveConsentRequest).not.toHaveBeenCalled();
  });

  it("refuses a daily limit above the maximum", async () => {
    const user = userEvent.setup();
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    await permissionsGroup();
    const limit = screen.getByRole("spinbutton", { name: "Daily credit limit" });
    await user.clear(limit);
    await user.type(limit, "1001");
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(
      await screen.findByText("The daily limit can be at most 1000 credits."),
    ).toBeInTheDocument();
    expect(consentApi.approveConsentRequest).not.toHaveBeenCalled();
  });

  it("denies and returns to the client", async () => {
    const user = userEvent.setup();
    consentApi.denyConsentRequest.mockResolvedValue({
      redirectUrl: "http://127.0.0.1/callback?error=access_denied&state=xyz",
    });
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    await permissionsGroup();
    await user.click(screen.getByRole("button", { name: "Deny" }));
    await waitFor(() => {
      expect(navigation.leaveForClient).toHaveBeenCalledWith(
        "http://127.0.0.1/callback?error=access_denied&state=xyz",
      );
    });
  });

  it("never follows a redirect to another host", async () => {
    const user = userEvent.setup();
    consentApi.approveConsentRequest.mockResolvedValue({
      redirectUrl: "https://attacker.example/callback?code=abc",
    });
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    await permissionsGroup();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Motionile could not send you back to the app safely.",
    );
    expect(navigation.leaveForClient).not.toHaveBeenCalled();
  });

  it("explains an expired or used request", async () => {
    consentApi.readConsentRequest.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 404,
        code: "oauth_request_not_found",
        title: "Not found",
        detail: null,
      }),
    );
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This connection request has expired or was already used.",
    );
  });

  it("explains a blocked client on approval", async () => {
    const user = userEvent.setup();
    consentApi.approveConsentRequest.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 403,
        code: "mcp_client_blocked",
        title: "Blocked",
        detail: null,
      }),
    );
    renderWithQuery(<ConsentScreen requestId={REQUEST_ID} />);
    await permissionsGroup();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Motionile blocked this app, so it cannot be connected.",
    );
  });
});

describe("consent helpers", () => {
  it("prefills from an existing grant and clamps the limit", () => {
    const values = initialConsentValues(
      asRequest(
        consentRequest({
          existingGrant: {
            id: GRANT_ID,
            scopes: ["videos:create", "memory:read"],
            dailyCreditLimit: 5000,
            connectedAt: "2026-10-01T00:00:00Z",
          },
        }),
      ),
    );
    expect(values).toEqual({ scopes: ["videos:create"], dailyCreditLimit: "1000" });
  });

  it("accepts only the registered redirect host and path", () => {
    const client = asRequest(consentRequest()).client;
    expect(isSafeClientRedirect("http://127.0.0.1/callback?code=1", client)).toBe(true);
    expect(isSafeClientRedirect("http://127.0.0.1/other?code=1", client)).toBe(false);
    expect(isSafeClientRedirect("javascript:alert(1)", client)).toBe(false);
    expect(
      isSafeClientRedirect("https://claude.ai/api/mcp/auth_callback?code=1", {
        ...client,
        redirectUri: "https://claude.ai/api/mcp/auth_callback",
      }),
    ).toBe(true);
    expect(
      isSafeClientRedirect("http://claude.ai/api/mcp/auth_callback?code=1", {
        ...client,
        redirectUri: "http://claude.ai/api/mcp/auth_callback",
      }),
    ).toBe(false);
  });

  it("maps error codes from the authorization server", () => {
    expect(consentErrorMessage("invalid_redirect_uri")).toMatch(/did not register/);
    expect(consentErrorMessage("unknown")).toMatch(/could not be completed/);
  });

  it("serves the consent page with framing denied", () => {
    const rules = buildHeaderRules({
      isDevelopment: false,
      siteUrl: "https://motionile.test",
      apiUrl: "https://api.motionile.test",
    });
    const global = rules[0]?.headers ?? [];
    expect(global).toContainEqual({ key: "X-Frame-Options", value: "DENY" });
    expect(global.find((header) => header.key === "Content-Security-Policy")?.value).toContain(
      "frame-ancestors 'none'",
    );
  });
});
