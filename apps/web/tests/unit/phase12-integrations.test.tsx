import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiKeysSection } from "@/features/integrations/components/api-keys-section";
import { ConnectedClients } from "@/features/integrations/components/connected-clients";
import { deriveMcpServerUrl } from "@/features/integrations/mcp-url";
import {
  apiKeyFormSchema,
  buildApiKeyRequest,
  grantLimitFormSchema,
} from "@/features/integrations/schemas/integrations.schema";
import { ApiError } from "@/lib/api/api-error";

import { apiKey, grant, GRANT_ID, KEY_ID, publicSettings } from "./phase12-fixtures";
import { renderWithQuery } from "./render-with-query";

const integrationsApi = vi.hoisted(() => ({
  listGrants: vi.fn(),
  updateGrantLimit: vi.fn(),
  revokeGrant: vi.fn(),
  listApiKeys: vi.fn(),
  createApiKey: vi.fn(),
  revokeApiKey: vi.fn(),
}));
const platformApi = vi.hoisted(() => ({ publicSettings: vi.fn(), evaluatedFlags: vi.fn() }));

vi.mock("@/features/integrations/api/integrations.api", () => integrationsApi);
vi.mock("@/features/platform/api/platform.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...platformApi,
}));

const emptyPage = { items: [], nextCursor: null };

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(560);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
  platformApi.publicSettings.mockResolvedValue(publicSettings());
  integrationsApi.listGrants.mockResolvedValue({ items: [grant()], nextCursor: null });
  integrationsApi.listApiKeys.mockResolvedValue(emptyPage);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("API keys", () => {
  it("shows a new key once with a warning and never again after closing", async () => {
    const user = userEvent.setup();
    integrationsApi.createApiKey.mockResolvedValue({
      apiKey: apiKey({ name: "Nightly script" }),
      key: "mtl_example_keyvalue",
    });
    renderWithQuery(<ApiKeysSection />);
    expect(await screen.findByRole("region", { name: "No API keys" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Create API key" }));
    const dialog = screen.getByRole("dialog", { name: "Create an API key" });
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Nightly script");
    await user.click(within(dialog).getByRole("checkbox", { name: "See your credits" }));
    await user.click(within(dialog).getByRole("button", { name: "Create key" }));

    const reveal = await screen.findByRole("dialog", { name: "Copy your API key" });
    expect(within(reveal).getByRole("textbox", { name: "API key" })).toHaveValue(
      "mtl_example_keyvalue",
    );
    expect(within(reveal).getByRole("note", { name: "Shown once" })).toHaveTextContent(
      "This is the only time the key is shown.",
    );
    expect(integrationsApi.createApiKey).toHaveBeenCalledWith({
      name: "Nightly script",
      scopes: ["catalog:read", "videos:read"],
    });

    await user.click(within(reveal).getByRole("button", { name: "Done" }));
    await waitFor(() => {
      expect(screen.queryByDisplayValue("mtl_example_keyvalue")).not.toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: "Create API key" }));
    expect(screen.getByRole("dialog", { name: "Create an API key" })).toBeInTheDocument();
    expect(screen.queryByDisplayValue("mtl_example_keyvalue")).not.toBeInTheDocument();
  });

  it("requires at least one permission", async () => {
    const user = userEvent.setup();
    renderWithQuery(<ApiKeysSection />);
    await user.click(await screen.findByRole("button", { name: "Create API key" }));
    const dialog = screen.getByRole("dialog", { name: "Create an API key" });
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Empty");
    for (const name of ["Browse the catalog", "See your videos", "See your credits"]) {
      await user.click(within(dialog).getByRole("checkbox", { name }));
    }
    await user.click(within(dialog).getByRole("button", { name: "Create key" }));
    expect(await within(dialog).findByText("Choose at least one permission.")).toBeInTheDocument();
    expect(integrationsApi.createApiKey).not.toHaveBeenCalled();
  });

  it("explains the key limit from the server", async () => {
    const user = userEvent.setup();
    integrationsApi.createApiKey.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 409,
        code: "api_key_limit_reached",
        title: "Limit",
        detail: null,
        extensions: { maximum: 10 },
      }),
    );
    renderWithQuery(<ApiKeysSection />);
    await user.click(await screen.findByRole("button", { name: "Create API key" }));
    const dialog = screen.getByRole("dialog", { name: "Create an API key" });
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "One too many");
    await user.click(within(dialog).getByRole("button", { name: "Create key" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "You can have at most 10 API keys.",
    );
  });

  it("revokes a key after confirmation", async () => {
    const user = userEvent.setup();
    integrationsApi.listApiKeys.mockResolvedValue({ items: [apiKey()], nextCursor: null });
    integrationsApi.revokeApiKey.mockResolvedValue(undefined);
    renderWithQuery(<ApiKeysSection />);
    const table = await screen.findByRole("table", { name: "API keys" });
    expect(within(table).getByText("mtl_ab12cd_…")).toBeInTheDocument();
    await user.click(within(table).getByRole("button", { name: "Revoke the key Nightly script" }));
    await user.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Revoke key" }),
    );
    await waitFor(() => {
      expect(integrationsApi.revokeApiKey).toHaveBeenCalledWith(KEY_ID);
    });
  });
});

describe("connected assistants", () => {
  it("lists a client with its host, verification and permissions", async () => {
    renderWithQuery(<ConnectedClients />);
    const table = await screen.findByRole("table", { name: "Connected assistants" });
    expect(within(table).getByText("claude.ai")).toBeInTheDocument();
    expect(within(table).getByText("Verified")).toBeInTheDocument();
    const permissions = within(table).getByRole("list", { name: "Permissions of Claude" });
    expect(
      within(permissions)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Browse the catalog", "Create videos"]);
  });

  it("keeps the daily limit within the maximum", async () => {
    const user = userEvent.setup();
    integrationsApi.updateGrantLimit.mockResolvedValue(grant({ dailyCreditLimit: 300 }));
    renderWithQuery(<ConnectedClients />);
    await user.click(await screen.findByRole("button", { name: "Edit the daily limit of Claude" }));
    const dialog = screen.getByRole("dialog", { name: "Daily credit limit for Claude" });
    const input = within(dialog).getByRole("spinbutton", { name: "Daily credit limit" });
    await user.clear(input);
    await user.type(input, "6000");
    await user.click(within(dialog).getByRole("button", { name: "Save limit" }));
    expect(
      await within(dialog).findByText("The daily limit can be at most 5000 credits."),
    ).toBeInTheDocument();
    expect(integrationsApi.updateGrantLimit).not.toHaveBeenCalled();
    await user.clear(input);
    await user.type(input, "300");
    await user.click(within(dialog).getByRole("button", { name: "Save limit" }));
    await waitFor(() => {
      expect(integrationsApi.updateGrantLimit).toHaveBeenCalledWith(GRANT_ID, 300);
    });
  });

  it("disconnects a client after confirmation", async () => {
    const user = userEvent.setup();
    integrationsApi.revokeGrant.mockResolvedValue(undefined);
    renderWithQuery(<ConnectedClients />);
    await user.click(await screen.findByRole("button", { name: "Disconnect Claude" }));
    await user.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Disconnect" }),
    );
    await waitFor(() => {
      expect(integrationsApi.revokeGrant).toHaveBeenCalledWith(GRANT_ID);
    });
  });

  it("links to the guide when nothing is connected", async () => {
    integrationsApi.listGrants.mockResolvedValue(emptyPage);
    renderWithQuery(<ConnectedClients />);
    const empty = await screen.findByRole("region", { name: "No assistants connected" });
    expect(within(empty).getByRole("link", { name: "See how to connect" })).toHaveAttribute(
      "href",
      "/integrations/mcp",
    );
  });
});

describe("integration schemas", () => {
  const now = new Date("2026-11-05T12:00:00");

  it("accepts an expiry after today and within a year only", () => {
    const schema = apiKeyFormSchema(5000, () => now);
    const base = { name: "Key", scopes: ["videos:read" as const], dailyCreditLimit: "" };
    expect(schema.safeParse({ ...base, expiresOn: "2026-12-01" }).success).toBe(true);
    expect(schema.safeParse({ ...base, expiresOn: "2026-11-04" }).success).toBe(false);
    expect(schema.safeParse({ ...base, expiresOn: "2027-12-01" }).success).toBe(false);
    expect(schema.safeParse({ ...base, expiresOn: "" }).success).toBe(true);
  });

  it("bounds the optional daily limit and builds the request", () => {
    const schema = apiKeyFormSchema(100, () => now);
    const values = {
      name: " Key ",
      scopes: ["videos:read" as const, "videos:read" as const],
      expiresOn: "2026-12-01",
      dailyCreditLimit: "50",
    };
    expect(schema.safeParse({ ...values, dailyCreditLimit: "101" }).success).toBe(false);
    expect(schema.safeParse({ ...values, dailyCreditLimit: "-1" }).success).toBe(false);
    const request = buildApiKeyRequest(values);
    expect(request).toMatchObject({ name: "Key", scopes: ["videos:read"], dailyCreditLimit: 50 });
    expect(request.expiresAt).toMatch(/Z$/);
  });

  it("allows a grant limit from 0 to the maximum", () => {
    const schema = grantLimitFormSchema(1000);
    expect(schema.safeParse({ dailyCreditLimit: "0" }).success).toBe(true);
    expect(schema.safeParse({ dailyCreditLimit: "1000" }).success).toBe(true);
    expect(schema.safeParse({ dailyCreditLimit: "1001" }).success).toBe(false);
    expect(schema.safeParse({ dailyCreditLimit: "1.5" }).success).toBe(false);
  });

  it("derives the MCP server address from the site address", () => {
    expect(deriveMcpServerUrl("https://www.motionile.com")).toBe("https://mcp.motionile.com/mcp");
    expect(deriveMcpServerUrl("http://localhost:3000")).toBe("https://mcp.localhost/mcp");
  });
});
