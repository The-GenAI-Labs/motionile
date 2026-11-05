import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { setupServer } from "msw/node";
import { type ReactElement, useEffect } from "react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiKeysSection } from "@/features/integrations/components/api-keys-section";
import { ConfirmationView } from "@/features/mcp-confirmations/components/confirmation-view";
import { ConsentScreen } from "@/features/oauth-consent/components/consent-screen";
import { ReportDialog } from "@/features/reports/components/report-dialog";
import { ContactForm } from "@/features/support/components/contact-form";
import { apiClient } from "@/lib/api/client";

import { CONFIRMATION_TOKEN, REQUEST_ID, SHARE_SLUG } from "../unit/phase12-fixtures";
import { phase12Handlers, type Phase12Recorder } from "./handlers/phase12";

const navigation = vi.hoisted(() => ({ leaveForClient: vi.fn() }));
vi.mock("@/features/oauth-consent/navigate", () => navigation);
vi.mock("@/components/shared/turnstile-field", () => ({
  TurnstileField: ({
    onToken,
    resetKey,
  }: {
    onToken: (value: string) => void;
    resetKey: number;
  }) => {
    useEffect(() => {
      onToken("turnstile-token");
    }, [onToken, resetKey]);
    return null;
  },
}));

const origin = window.location.origin;
const originalBaseURL = apiClient.defaults.baseURL;
const recorder: Phase12Recorder = { requests: [] };
const server = setupServer(...phase12Handlers(origin, recorder));
let client: QueryClient;

const mount = (element: ReactElement) =>
  render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);

const lastRequest = (path: string) =>
  [...recorder.requests].reverse().find((request) => request.path === path);

beforeAll(() => {
  apiClient.defaults.baseURL = origin;
  server.listen({ onUnhandledFrame: "error" });
});
afterAll(() => {
  if (originalBaseURL === undefined) delete apiClient.defaults.baseURL;
  else apiClient.defaults.baseURL = originalBaseURL;
  server.close();
});
beforeEach(() => {
  vi.clearAllMocks();
  recorder.requests = [];
  document.cookie = "mo_csrf=csrf-token; path=/";
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(560);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(1200);
  client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
});
afterEach(() => {
  client.clear();
  vi.restoreAllMocks();
});

describe("Phase 12 flows over HTTP with the generated contract", () => {
  it("creates an API key with the CSRF header and shows it once", async () => {
    const user = userEvent.setup();
    mount(<ApiKeysSection />);
    await user.click(await screen.findByRole("button", { name: "Create API key" }));
    const dialog = screen.getByRole("dialog", { name: "Create an API key" });
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "CI script");
    await user.click(within(dialog).getByRole("button", { name: "Create key" }));
    expect(await screen.findByRole("textbox", { name: "API key" })).toHaveValue("mtl_example_key");
    const sent = lastRequest("/v1/integrations/api-keys");
    expect(sent?.body).toEqual({
      name: "CI script",
      scopes: ["catalog:read", "videos:read", "credits:read"],
    });
    expect(sent?.headers.get("X-CSRF-Token")).toBe("csrf-token");
  });

  it("approves a consent request and leaves for the client redirect", async () => {
    const user = userEvent.setup();
    mount(<ConsentScreen requestId={REQUEST_ID} />);
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(navigation.leaveForClient).toHaveBeenCalledWith(
        "http://127.0.0.1/callback?code=code-1&state=state-1&iss=https%3A%2F%2Fapi",
      );
    });
    const sent = lastRequest(`/v1/oauth/requests/${REQUEST_ID}/approve`);
    expect(sent?.body).toEqual({
      scopes: ["catalog:read", "videos:create"],
      dailyCreditLimit: 200,
    });
    expect(sent?.headers.get("X-CSRF-Token")).toBe("csrf-token");
  });

  it("confirms an assistant action once", async () => {
    const user = userEvent.setup();
    mount(<ConfirmationView token={CONFIRMATION_TOKEN} />);
    expect(
      await screen.findByText("Prefers short videos with worked examples."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("status", { name: "Done" })).toHaveTextContent(
      "Saved the memory.",
    );
    expect(
      recorder.requests.filter(
        (request) => request.path === `/v1/mcp-confirmations/${CONFIRMATION_TOKEN}`,
      ),
    ).toHaveLength(1);
  });

  it("sends a signed-out report with the Turnstile header", async () => {
    const user = userEvent.setup();
    mount(<ReportDialog shareSlug={SHARE_SLUG} />);
    await user.click(screen.getByRole("button", { name: "Report" }));
    const dialog = screen.getByRole("dialog", { name: "Report this video" });
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Reason" }), "privacy");
    await user.click(within(dialog).getByRole("button", { name: "Send report" }));
    expect(await screen.findByRole("dialog", { name: "Report sent" })).toBeInTheDocument();
    const sent = lastRequest("/v1/reports");
    expect(sent?.body).toEqual({ shareSlug: SHARE_SLUG, reason: "privacy" });
    expect(sent?.headers.get("X-Turnstile-Token")).toBe("turnstile-token");
  });

  it("sends the contact form with the Turnstile header", async () => {
    const user = userEvent.setup();
    mount(<ContactForm />);
    const form = screen.getByRole("form", { name: "Contact form" });
    await user.type(within(form).getByRole("textbox", { name: "Name" }), "Ravi");
    await user.type(within(form).getByRole("textbox", { name: "Email" }), "ravi@example.com");
    await user.type(within(form).getByRole("textbox", { name: "Subject" }), "Grievance: data");
    await user.type(
      within(form).getByRole("textbox", { name: "Message" }),
      "Please export my data.",
    );
    await user.click(within(form).getByRole("button", { name: "Send message" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Message sent");
    expect(lastRequest("/v1/contact")?.headers.get("X-Turnstile-Token")).toBe("turnstile-token");
  });
});
