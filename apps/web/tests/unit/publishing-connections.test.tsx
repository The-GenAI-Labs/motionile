import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ConnectionsManager } from "@/features/publishing/components/connections-manager";
import { parseCallback } from "@/features/publishing/schemas/publishing.schema";
import type { ConnectionCallback } from "@/features/publishing/types/publishing.types";
import { ApiError } from "@/lib/api/api-error";

import {
  account,
  allFlagsOn,
  devtoAccount,
  expiredLinkedIn,
  SELECTION_ID,
  selectionView,
  YOUTUBE_ACCOUNT_ID,
} from "./publishing-fixtures";
import { renderWithQuery } from "./render-with-query";

const publishingApi = vi.hoisted(() => ({
  listAccounts: vi.fn(),
  connectWithKey: vi.fn(),
  validateAccount: vi.fn(),
  disconnectAccount: vi.fn(),
  startOAuth: vi.fn(),
  getSelection: vi.fn(),
  chooseSelection: vi.fn(),
}));
const platformApi = vi.hoisted(() => ({ evaluatedFlags: vi.fn() }));
const navigation = vi.hoisted(() => ({ replace: vi.fn() }));
const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));

vi.mock("@/features/publishing/api/publishing.api", () => publishingApi);
vi.mock("@/features/platform/api/platform.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...platformApi,
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: navigation.replace }),
}));
vi.mock("sonner", () => ({ toast: toasts }));

const problem = (code: string, status: number) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null });

const assign = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("location", { assign });
  platformApi.evaluatedFlags.mockResolvedValue(allFlagsOn);
  publishingApi.listAccounts.mockResolvedValue({ items: [], nextCursor: null });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const open = async (callback: ConnectionCallback | null = null) => {
  const view = renderWithQuery(<ConnectionsManager callback={callback} />);
  await screen.findByRole("heading", { level: 2, name: "Video platforms" });
  return view;
};

const card = (name: string) => screen.getByRole("article", { name });

describe("platform groups", () => {
  it("lists every platform under its kind with a way to connect it", async () => {
    await open();

    for (const kind of ["Video platforms", "Social networks", "Blogs and articles"]) {
      expect(screen.getByRole("region", { name: kind })).toBeInTheDocument();
    }
    const video = within(screen.getByRole("region", { name: "Video platforms" }));
    expect(
      video.getAllByRole("article").map((item) => item.getAttribute("aria-labelledby")),
    ).toEqual([
      "platform-youtube-heading",
      "platform-tiktok-heading",
      "platform-instagram-heading",
    ]);
    expect(within(card("YouTube")).getByRole("button", { name: "Connect YouTube" })).toBeEnabled();
    expect(
      within(card("DEV Community")).getByRole("button", { name: "Connect DEV Community" }),
    ).toBeEnabled();
  });

  it("shows Coming soon, and no connect button, for platforms whose flag is off", async () => {
    await open();

    const tiktok = within(card("TikTok"));
    expect(tiktok.getByText("Coming soon")).toBeInTheDocument();
    expect(tiktok.queryByRole("button")).not.toBeInTheDocument();
    expect(within(card("YouTube")).queryByText("Coming soon")).not.toBeInTheDocument();
  });

  it("shows Coming soon everywhere while the global publishing flag is off", async () => {
    platformApi.evaluatedFlags.mockResolvedValue({
      flags: { ...allFlagsOn.flags, "publishing.enabled": false },
    });
    await open();

    expect(screen.getAllByText("Coming soon")).toHaveLength(12);
    expect(screen.queryByRole("button", { name: /^Connect / })).not.toBeInTheDocument();
  });

  it("offers a retry when the availability cannot be loaded", async () => {
    platformApi.evaluatedFlags.mockRejectedValueOnce(problem("service_unavailable", 503));
    renderWithQuery(<ConnectionsManager callback={null} />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not check which platforms are ready.");

    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("heading", { level: 2, name: "Video platforms" })).toBeVisible();
  });

  it("counts the accounts connected to each platform", async () => {
    publishingApi.listAccounts.mockResolvedValue({
      items: [account(), account({ id: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9e09" })],
      nextCursor: null,
    });
    await open();

    expect(await within(card("YouTube")).findByText("2 accounts connected")).toBeInTheDocument();
  });
});

describe("OAuth connect", () => {
  it("starts the connection with the CSRF protected request and then goes to the platform", async () => {
    publishingApi.startOAuth.mockResolvedValue("https://accounts.google.com/o/oauth2/v2/auth?s=1");
    await open();

    await userEvent.click(within(card("YouTube")).getByRole("button", { name: "Connect YouTube" }));

    await waitFor(() => {
      expect(assign).toHaveBeenCalledExactlyOnceWith(
        "https://accounts.google.com/o/oauth2/v2/auth?s=1",
      );
    });
    expect(publishingApi.startOAuth).toHaveBeenCalledExactlyOnceWith({
      platform: "youtube",
      variant: "default",
    });
  });

  it("lets LinkedIn connect a profile or a Company Page", async () => {
    publishingApi.startOAuth.mockResolvedValue("https://www.linkedin.com/oauth/v2/authorization");
    await open();
    const linkedin = within(card("LinkedIn"));

    expect(linkedin.getByRole("button", { name: "Connect LinkedIn Profile" })).toBeEnabled();
    await userEvent.click(linkedin.getByRole("button", { name: "Connect LinkedIn Company Pages" }));

    await waitFor(() => {
      expect(publishingApi.startOAuth).toHaveBeenCalledExactlyOnceWith({
        platform: "linkedin",
        variant: "pages",
      });
    });
  });

  it("says why a connection could not start and lets the user try again", async () => {
    publishingApi.startOAuth.mockRejectedValue(problem("platform_not_configured", 503));
    await open();

    await userEvent.click(within(card("YouTube")).getByRole("button", { name: "Connect YouTube" }));

    expect(await within(card("YouTube")).findByRole("alert")).toHaveTextContent(
      "Connecting to this platform is not set up yet.",
    );
    expect(assign).not.toHaveBeenCalled();
    expect(within(card("YouTube")).getByRole("button", { name: "Connect YouTube" })).toBeEnabled();
  });

  it("does not leave the page when the server sends an unsafe address", async () => {
    publishingApi.startOAuth.mockRejectedValue(problem("authorization_url_invalid", 0));
    await open();

    await userEvent.click(within(card("YouTube")).getByRole("button", { name: "Connect YouTube" }));

    expect(await within(card("YouTube")).findByRole("alert")).toHaveTextContent(
      "cannot open safely",
    );
    expect(assign).not.toHaveBeenCalled();
  });
});

describe("key connect", () => {
  const openDialog = async (platform: string) => {
    await open();
    await userEvent.click(
      within(card(platform)).getByRole("button", { name: `Connect ${platform}` }),
    );
    return screen.findByRole("dialog", { name: `Connect ${platform}` });
  };

  it("explains where to find the DEV key and links to the right settings page", async () => {
    const dialog = within(await openDialog("DEV Community"));

    expect(dialog.getByText(/open Settings, then Extensions/)).toBeInTheDocument();
    expect(dialog.getByText(/Generate API Key/)).toBeInTheDocument();
    const link = dialog.getByRole("link", { name: /Open DEV extension settings/ });
    expect(link).toHaveAttribute("href", "https://dev.to/settings/extensions");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(dialog.getByLabelText("API key")).toHaveAttribute("type", "password");
  });

  it("refuses to submit an empty key and sends nothing", async () => {
    const dialog = within(await openDialog("DEV Community"));

    await userEvent.click(dialog.getByRole("button", { name: "Verify and connect" }));

    expect(await dialog.findByText("API key is required.")).toBeInTheDocument();
    expect(publishingApi.connectWithKey).not.toHaveBeenCalled();
  });

  it("connects with the trimmed key, closes the dialog and refreshes the accounts", async () => {
    publishingApi.connectWithKey.mockResolvedValue(devtoAccount);
    const dialog = within(await openDialog("DEV Community"));
    publishingApi.listAccounts.mockResolvedValue({ items: [devtoAccount], nextCursor: null });

    await userEvent.type(dialog.getByLabelText("API key"), "  dev-key-123  ");
    await userEvent.click(dialog.getByRole("button", { name: "Verify and connect" }));

    await waitFor(() => {
      expect(publishingApi.connectWithKey).toHaveBeenCalledExactlyOnceWith({
        platform: "devto",
        credentials: { api_key: "dev-key-123" },
      });
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(toasts.success).toHaveBeenCalledWith("DEV Community connected");
    expect(await screen.findByRole("article", { name: "DEV Community ada" })).toBeInTheDocument();
  });

  it("asks WordPress for the site, the username and the application password", async () => {
    publishingApi.connectWithKey.mockResolvedValue(account({ platform: "wordpress" }));
    const dialog = within(await openDialog("WordPress"));

    await userEvent.type(dialog.getByLabelText("Site address"), "http://blog.example.com");
    await userEvent.type(dialog.getByLabelText("WordPress username"), "ada");
    await userEvent.type(dialog.getByLabelText("Application password"), "abcd efgh");
    await userEvent.click(dialog.getByRole("button", { name: "Verify and connect" }));

    expect(
      await dialog.findByText("Enter an address that starts with https://."),
    ).toBeInTheDocument();
    expect(publishingApi.connectWithKey).not.toHaveBeenCalled();

    await userEvent.clear(dialog.getByLabelText("Site address"));
    await userEvent.type(dialog.getByLabelText("Site address"), "https://blog.example.com");
    await userEvent.click(dialog.getByRole("button", { name: "Verify and connect" }));

    await waitFor(() => {
      expect(publishingApi.connectWithKey).toHaveBeenCalledExactlyOnceWith({
        platform: "wordpress",
        credentials: {
          site_url: "https://blog.example.com",
          username: "ada",
          application_password: "abcd efgh",
        },
      });
    });
  });

  it("checks the shape of the Ghost Admin API key and the site address", async () => {
    const dialog = within(await openDialog("Ghost"));

    await userEvent.type(dialog.getByLabelText("Site address"), "https://blog.example.com");
    await userEvent.type(dialog.getByLabelText("Admin API key"), "nocolonhere");
    await userEvent.click(dialog.getByRole("button", { name: "Verify and connect" }));

    expect(
      await dialog.findByText("The Admin API key has an ID and a secret separated by a colon."),
    ).toBeInTheDocument();
    expect(publishingApi.connectWithKey).not.toHaveBeenCalled();
  });

  it("shows the platform's complaint next to the field it concerns", async () => {
    publishingApi.connectWithKey.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 422,
        code: "credential_fields_invalid",
        title: "Invalid",
        detail: null,
        fieldErrors: [{ field: "credentials.api_key", message: "Unknown field.", type: "x" }],
      }),
    );
    const dialog = within(await openDialog("DEV Community"));

    await userEvent.type(dialog.getByLabelText("API key"), "dev-key");
    await userEvent.click(dialog.getByRole("button", { name: "Verify and connect" }));

    expect(await dialog.findByText("Unknown field.")).toBeInTheDocument();
    expect(dialog.getAllByRole("alert")).toHaveLength(1);
  });

  it("explains a rejected key and keeps the dialog open", async () => {
    publishingApi.connectWithKey.mockRejectedValue(problem("connection_rejected", 422));
    const dialog = within(await openDialog("DEV Community"));

    await userEvent.type(dialog.getByLabelText("API key"), "wrong");
    await userEvent.click(dialog.getByRole("button", { name: "Verify and connect" }));

    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "The platform did not accept this connection.",
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(toasts.success).not.toHaveBeenCalled();
  });

  it("does not keep a typed key when the dialog is closed", async () => {
    const dialog = within(await openDialog("DEV Community"));

    await userEvent.type(dialog.getByLabelText("API key"), "dev-key");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    await userEvent.click(
      within(card("DEV Community")).getByRole("button", { name: "Connect DEV Community" }),
    );

    expect(
      within(await screen.findByRole("dialog", { name: "Connect DEV Community" })).getByLabelText(
        "API key",
      ),
    ).toHaveValue("");
  });
});

describe("connected accounts", () => {
  it("explains that nothing is connected yet", async () => {
    await open();

    expect(await screen.findByRole("region", { name: "No accounts connected yet" })).toBeVisible();
  });

  it("shows the avatar fallback, handle, status, last check and permissions of an account", async () => {
    publishingApi.listAccounts.mockResolvedValue({ items: [account()], nextCursor: null });
    await open();

    const item = within(await screen.findByRole("article", { name: "YouTube @explainers" }));
    expect(item.getByRole("heading", { level: 3, name: "Explainers Channel" })).toBeVisible();
    expect(item.getByText("Connected")).toBeVisible();
    expect(item.getByText("YouTube · @explainers · channel")).toBeVisible();
    expect(item.getByText(/Last checked/)).toBeVisible();
    expect(item.getByText("Permissions (2)")).toBeVisible();
    expect(
      item.getByRole("list", { name: "Permissions granted for YouTube @explainers", hidden: true }),
    ).toHaveTextContent("https://www.googleapis.com/auth/youtube.upload");
  });

  it("says when an account was never checked and hides credentials entirely", async () => {
    publishingApi.listAccounts.mockResolvedValue({ items: [devtoAccount], nextCursor: null });
    await open();

    const item = within(await screen.findByRole("article", { name: "DEV Community ada" }));
    expect(item.getByText("Not checked yet")).toBeVisible();
    expect(item.queryByText(/Permissions/)).not.toBeInTheDocument();
    expect(item.queryByText(/token|secret|password/i)).not.toBeInTheDocument();
  });

  it("loads every page of accounts", async () => {
    publishingApi.listAccounts
      .mockResolvedValueOnce({ items: [account()], nextCursor: "next" })
      .mockResolvedValueOnce({ items: [devtoAccount], nextCursor: null });
    await open();

    expect(await screen.findByRole("article", { name: "DEV Community ada" })).toBeVisible();
    expect(screen.getByRole("article", { name: "YouTube @explainers" })).toBeVisible();
    expect(publishingApi.listAccounts).toHaveBeenLastCalledWith(
      { includeDisconnected: false },
      "next",
    );
  });

  it("reports a failed list and retries it", async () => {
    publishingApi.listAccounts.mockRejectedValueOnce(problem("service_unavailable", 503));
    await open();

    const alert = await screen.findByRole("alert");
    publishingApi.listAccounts.mockResolvedValue({ items: [account()], nextCursor: null });
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("article", { name: "YouTube @explainers" })).toBeVisible();
  });

  it("checks an account now and tells the user it works", async () => {
    publishingApi.listAccounts.mockResolvedValue({ items: [account()], nextCursor: null });
    publishingApi.validateAccount.mockResolvedValue(account());
    await open();

    await userEvent.click(
      await screen.findByRole("button", { name: "Check YouTube @explainers now" }),
    );

    await waitFor(() => {
      expect(publishingApi.validateAccount).toHaveBeenCalledExactlyOnceWith(YOUTUBE_ACCOUNT_ID);
    });
    await waitFor(() => {
      expect(toasts.success).toHaveBeenCalledWith("YouTube @explainers is working");
    });
  });

  it("explains why a check failed", async () => {
    publishingApi.listAccounts.mockResolvedValue({ items: [account()], nextCursor: null });
    publishingApi.validateAccount.mockRejectedValue(problem("platform_unavailable", 502));
    await open();

    await userEvent.click(
      await screen.findByRole("button", { name: "Check YouTube @explainers now" }),
    );

    await waitFor(() => {
      expect(toasts.error).toHaveBeenCalledWith(expect.stringContaining("did not answer"));
    });
  });

  it("offers Reconnect only for accounts that need it, using the Pages variant for organisations", async () => {
    publishingApi.listAccounts.mockResolvedValue({
      items: [account(), expiredLinkedIn],
      nextCursor: null,
    });
    publishingApi.startOAuth.mockResolvedValue("https://www.linkedin.com/oauth/v2/authorization");
    await open();

    const healthy = within(await screen.findByRole("article", { name: "YouTube @explainers" }));
    expect(healthy.queryByRole("button", { name: /Reconnect/ })).not.toBeInTheDocument();
    const expired = within(screen.getByRole("article", { name: "LinkedIn Acme Learning" }));
    expect(expired.getByText("Needs reconnecting")).toBeVisible();
    expect(expired.getByText(/Access has expired/)).toBeVisible();

    await userEvent.click(
      expired.getByRole("button", { name: "Reconnect LinkedIn Acme Learning" }),
    );

    await waitFor(() => {
      expect(publishingApi.startOAuth).toHaveBeenCalledExactlyOnceWith({
        platform: "linkedin",
        variant: "pages",
      });
    });
  });

  it("reconnects a key based account through the key dialog", async () => {
    publishingApi.listAccounts.mockResolvedValue({
      items: [{ ...devtoAccount, status: "revoked" }],
      nextCursor: null,
    });
    await open();

    await userEvent.click(
      await screen.findByRole("button", { name: "Reconnect DEV Community ada" }),
    );

    expect(await screen.findByRole("dialog", { name: "Connect DEV Community" })).toBeVisible();
    expect(publishingApi.startOAuth).not.toHaveBeenCalled();
  });

  it("asks before disconnecting and does nothing when the user cancels", async () => {
    publishingApi.listAccounts.mockResolvedValue({ items: [account()], nextCursor: null });
    await open();

    await userEvent.click(
      await screen.findByRole("button", { name: "Disconnect YouTube @explainers" }),
    );
    const confirm = await screen.findByRole("alertdialog", {
      name: "Disconnect YouTube @explainers?",
    });
    expect(confirm).toHaveTextContent("Posts already published stay where they are");

    await userEvent.click(within(confirm).getByRole("button", { name: "Cancel" }));

    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    });
    expect(publishingApi.disconnectAccount).not.toHaveBeenCalled();
  });

  it("disconnects after the user confirms and refreshes the list", async () => {
    publishingApi.listAccounts.mockResolvedValue({ items: [account()], nextCursor: null });
    publishingApi.disconnectAccount.mockResolvedValue(undefined);
    await open();

    await userEvent.click(
      await screen.findByRole("button", { name: "Disconnect YouTube @explainers" }),
    );
    publishingApi.listAccounts.mockResolvedValue({ items: [], nextCursor: null });
    await userEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Disconnect" }),
    );

    await waitFor(() => {
      expect(publishingApi.disconnectAccount).toHaveBeenCalledExactlyOnceWith(YOUTUBE_ACCOUNT_ID);
    });
    await waitFor(() => {
      expect(toasts.success).toHaveBeenCalledWith("YouTube @explainers disconnected");
    });
    expect(await screen.findByRole("region", { name: "No accounts connected yet" })).toBeVisible();
  });

  it("keeps the confirmation open with a message when disconnecting fails", async () => {
    publishingApi.listAccounts.mockResolvedValue({ items: [account()], nextCursor: null });
    publishingApi.disconnectAccount.mockRejectedValue(problem("account_not_found", 404));
    await open();

    await userEvent.click(
      await screen.findByRole("button", { name: "Disconnect YouTube @explainers" }),
    );
    const confirm = within(await screen.findByRole("alertdialog"));
    await userEvent.click(confirm.getByRole("button", { name: "Disconnect" }));

    expect(await confirm.findByRole("alert")).toHaveTextContent("This account no longer exists.");
    expect(toasts.success).not.toHaveBeenCalled();
  });
});

describe("connection result", () => {
  const callbackFrom = (params: Record<string, string>): ConnectionCallback => {
    const parsed = parseCallback(params);
    if (parsed === null) {
      throw new Error("Expected a valid callback.");
    }
    return parsed;
  };

  it("confirms a connected platform and clears the address when dismissed", async () => {
    await open(callbackFrom({ result: "connected", platform: "youtube" }));

    expect(screen.getByRole("status")).toHaveTextContent("YouTube is connected.");
    await userEvent.click(screen.getByRole("button", { name: "Dismiss message" }));

    expect(navigation.replace).toHaveBeenCalledExactlyOnceWith("/settings/connections");
  });

  it("tells the user nothing was connected after a denial", async () => {
    await open(callbackFrom({ result: "denied", platform: "tiktok" }));

    expect(screen.getByRole("status")).toHaveTextContent(
      "You chose not to give Motionile access to TikTok, so nothing was connected.",
    );
  });

  it("explains a failure from its problem code", async () => {
    await open(
      callbackFrom({
        result: "failed",
        platform: "instagram",
        code: "instagram_professional_required",
      }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Instagram was not connected. Only Instagram professional accounts can be connected.",
    );
  });

  it("falls back to a general sentence for a code it does not know", async () => {
    await open(callbackFrom({ result: "failed", platform: "x", code: "brand_new_problem" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "X was not connected. The connection could not be completed. Try again.",
    );
  });
});

describe("account selection", () => {
  const selectionCallback = (): ConnectionCallback => ({
    result: "selection",
    platform: "facebook",
    selection: SELECTION_ID,
    code: null,
  });

  it("lets the user choose which Pages to connect and connects only those", async () => {
    publishingApi.getSelection.mockResolvedValue(selectionView());
    publishingApi.chooseSelection.mockResolvedValue({
      accounts: [account({ platform: "facebook" }), account({ platform: "facebook" })],
    });
    await open(selectionCallback());

    const panel = within(await screen.findByRole("region", { name: "Choose accounts" }));
    expect(panel.getByText("Choose the Facebook Pages accounts to connect")).toBeVisible();
    const submit = panel.getByRole("button", { name: "Connect selected accounts" });
    expect(submit).toBeDisabled();

    await userEvent.click(panel.getByRole("checkbox", { name: /Acme Learning/ }));
    await userEvent.click(panel.getByRole("checkbox", { name: /Acme Labs/ }));
    await userEvent.click(panel.getByRole("button", { name: "Connect 2 selected" }));

    await waitFor(() => {
      expect(publishingApi.chooseSelection).toHaveBeenCalledExactlyOnceWith({
        selectionId: SELECTION_ID,
        externalAccountIds: ["page-1", "page-2"],
      });
    });
    await waitFor(() => {
      expect(navigation.replace).toHaveBeenCalledWith("/settings/connections");
    });
    expect(toasts.success).toHaveBeenCalledWith("2 Facebook Pages accounts connected");
  });

  it("lets the user untick an account before connecting", async () => {
    publishingApi.getSelection.mockResolvedValue(selectionView());
    await open(selectionCallback());

    const panel = within(await screen.findByRole("region", { name: "Choose accounts" }));
    const first = panel.getByRole("checkbox", { name: /Acme Learning/ });
    await userEvent.click(first);
    expect(panel.getByRole("button", { name: "Connect 1 selected" })).toBeEnabled();
    await userEvent.click(first);

    expect(panel.getByRole("button", { name: "Connect selected accounts" })).toBeDisabled();
  });

  it("can be cancelled without connecting anything", async () => {
    publishingApi.getSelection.mockResolvedValue(selectionView());
    await open(selectionCallback());

    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    expect(navigation.replace).toHaveBeenCalledExactlyOnceWith("/settings/connections");
    expect(publishingApi.chooseSelection).not.toHaveBeenCalled();
  });

  it("explains an expired selection and offers a way back", async () => {
    publishingApi.getSelection.mockRejectedValue(problem("selection_not_found", 404));
    await open(selectionCallback());

    const panel = within(await screen.findByRole("region", { name: "Choose accounts" }));
    expect(panel.getByRole("alert")).toHaveTextContent("The list of accounts expired.");
    await userEvent.click(panel.getByRole("button", { name: "Back to connections" }));

    expect(navigation.replace).toHaveBeenCalledExactlyOnceWith("/settings/connections");
  });

  it("keeps the choice when connecting fails", async () => {
    publishingApi.getSelection.mockResolvedValue(selectionView());
    publishingApi.chooseSelection.mockRejectedValue(problem("account_limit_reached", 409));
    await open(selectionCallback());

    const panel = within(await screen.findByRole("region", { name: "Choose accounts" }));
    await userEvent.click(panel.getByRole("checkbox", { name: /Acme Labs/ }));
    await userEvent.click(panel.getByRole("button", { name: "Connect 1 selected" }));

    expect(await panel.findByRole("alert")).toHaveTextContent("limit of connected accounts");
    expect(panel.getByRole("checkbox", { name: /Acme Labs/ })).toBeChecked();
    expect(navigation.replace).not.toHaveBeenCalled();
  });
});
