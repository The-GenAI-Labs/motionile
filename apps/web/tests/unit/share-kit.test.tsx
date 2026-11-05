import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ShareKitDialog } from "@/features/share-kit/components/share-kit-dialog";
import {
  composerLinks,
  facebookShareUrl,
  linkedinShareUrl,
  threadsIntentUrl,
  xIntentUrl,
  xLengthNote,
} from "@/features/share-kit/composer-links";

import { JOB_ID, RENDER_ID } from "./generation-fixtures";
import { landscape, portrait } from "./library-fixtures";
import { renderWithQuery } from "./render-with-query";

const libraryApi = vi.hoisted(() => ({ listRenditions: vi.fn() }));
const generationApi = vi.hoisted(() => ({ createShareLink: vi.fn(), revokeShareLinks: vi.fn() }));
const composerApi = vi.hoisted(() => ({ generateArticle: vi.fn() }));
const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));

vi.mock("@/features/library/api/library.api", () => libraryApi);
vi.mock("@/features/generation/api/generation.api", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  ...generationApi,
}));
vi.mock("@/features/publish-composer/api/composer.api", () => composerApi);
vi.mock("sonner", () => ({ toast: toasts }));

const SHARE_URL = "https://motionile.test/v/abc123";
const CAPTION = "Hash maps in 60 seconds #maps";

const open = async (props: Partial<Parameters<typeof ShareKitDialog>[0]> = {}) => {
  const user = userEvent.setup();
  renderWithQuery(
    <ShareKitDialog
      jobId={JOB_ID}
      renderId={RENDER_ID}
      title="Hash maps"
      caption={CAPTION}
      {...props}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Share kit" }));
  return { user, dialog: await screen.findByRole("dialog", { name: "Share kit" }) };
};

const createSharePage = async (user: ReturnType<typeof userEvent.setup>) => {
  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Create share page" })).toBeEnabled();
  });
  await user.click(screen.getByRole("button", { name: "Create share page" }));
  await screen.findByRole("textbox", { name: "Share page address" });
};

beforeEach(() => {
  vi.clearAllMocks();
  libraryApi.listRenditions.mockResolvedValue({
    items: [landscape, { ...portrait, subtitlesSrtUrl: "https://cdn.motionile.test/9x16.srt" }],
  });
  generationApi.createShareLink.mockResolvedValue({
    allowIndexing: false,
    aspect: "16:9",
    createdAt: "2026-11-03T08:00:00.000Z",
    renditionId: landscape.id,
    slug: "abc123",
    url: SHARE_URL,
    viewCount: 0,
  });
});

afterEach(() => {
  Reflect.deleteProperty(navigator, "canShare");
  Reflect.deleteProperty(navigator, "share");
  vi.unstubAllGlobals();
});

describe("composer link formats", () => {
  it("builds the documented X and Threads intents with percent-encoded text", () => {
    expect(xIntentUrl("Hello & goodbye #tides", null)).toBe(
      "https://x.com/intent/tweet?text=Hello%20%26%20goodbye%20%23tides",
    );
    expect(xIntentUrl("Hi", SHARE_URL)).toBe(
      `https://x.com/intent/tweet?text=Hi&url=${encodeURIComponent(SHARE_URL)}`,
    );
    expect(threadsIntentUrl("Hi there", SHARE_URL)).toBe(
      `https://www.threads.com/intent/post?text=Hi%20there&url=${encodeURIComponent(SHARE_URL)}`,
    );
  });

  it("shares the page address on LinkedIn and Facebook", () => {
    expect(linkedinShareUrl(SHARE_URL)).toBe(
      `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(SHARE_URL)}`,
    );
    expect(facebookShareUrl(SHARE_URL)).toBe(
      `https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(SHARE_URL)}`,
    );
  });

  it("needs the share page for the link-only composers", () => {
    const links = composerLinks("Hi", null);

    expect(links.map((link) => [link.id, link.href === null])).toEqual([
      ["x", false],
      ["threads", false],
      ["linkedin", true],
      ["facebook", true],
    ]);
  });

  it("warns when the text and link exceed the X limit using the weighted rules", () => {
    expect(xLengthNote("a".repeat(260), SHARE_URL)).toContain("284");
    expect(xLengthNote("a".repeat(100), SHARE_URL)).toBeNull();
  });
});

describe("share kit dialog", () => {
  it("offers a download for every finished version with subtitles", async () => {
    const { dialog } = await open();

    expect(
      await within(dialog).findByRole("link", { name: "Download 16:9 landscape video" }),
    ).toHaveAttribute("href", landscape.url);
    expect(
      within(dialog).getByRole("link", { name: "Download 9:16 portrait video" }),
    ).toBeVisible();
    expect(
      within(dialog).getByRole("link", { name: "Subtitles (SRT) for the 9:16 portrait video" }),
    ).toHaveAttribute("href", "https://cdn.motionile.test/9x16.srt");
  });

  it("copies the caption as it is edited", async () => {
    const { user, dialog } = await open();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");

    await user.click(within(dialog).getByRole("button", { name: "Copy caption" }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(CAPTION);
    });
    expect(toasts.success).toHaveBeenCalledWith("Caption copied");

    const field = within(dialog).getByRole("textbox", { name: "Text to post" });
    await user.clear(field);
    await user.type(field, "New words");
    await user.click(within(dialog).getByRole("button", { name: "Copy caption" }));
    await waitFor(() => {
      expect(writeText).toHaveBeenLastCalledWith("New words");
    });
  });

  it("tells the user when copying is blocked", async () => {
    const { user, dialog } = await open();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));

    await user.click(within(dialog).getByRole("button", { name: "Copy caption" }));

    await waitFor(() => {
      expect(toasts.error).toHaveBeenCalled();
    });
  });

  it("opens the X and Threads composers in a new tab with the caption filled in", async () => {
    const { dialog } = await open();
    const links = within(dialog).getByRole("list", { name: "Composer links" });

    const x = within(links).getByRole("link", { name: /Post on X/ });
    expect(x).toHaveAttribute(
      "href",
      `https://x.com/intent/tweet?text=${encodeURIComponent(CAPTION)}`,
    );
    expect(x).toHaveAttribute("target", "_blank");
    expect(x).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(links).getByRole("link", { name: /Post on Threads/ })).toHaveAttribute(
      "href",
      `https://www.threads.com/intent/post?text=${encodeURIComponent(CAPTION)}`,
    );
    expect(within(links).queryByRole("link", { name: /Post on LinkedIn/ })).not.toBeInTheDocument();
    expect(within(links).queryByRole("link", { name: /Post on Facebook/ })).not.toBeInTheDocument();
  });

  it("unlocks the LinkedIn and Facebook composers once the share page exists", async () => {
    const { user, dialog } = await open();

    await createSharePage(user);

    expect(generationApi.createShareLink).toHaveBeenCalledWith(JOB_ID, {
      aspect: "16:9",
      allowIndexing: false,
    });
    const links = within(dialog).getByRole("list", { name: "Composer links" });
    expect(within(links).getByRole("link", { name: /Post on LinkedIn/ })).toHaveAttribute(
      "href",
      linkedinShareUrl(SHARE_URL),
    );
    expect(within(links).getByRole("link", { name: /Post on Facebook/ })).toHaveAttribute(
      "href",
      facebookShareUrl(SHARE_URL),
    );
    expect(within(links).getByRole("link", { name: /Post on X/ })).toHaveAttribute(
      "href",
      xIntentUrl(CAPTION, SHARE_URL),
    );
  });

  it("writes an article on request and copies it as Markdown or HTML", async () => {
    composerApi.generateArticle.mockResolvedValue({
      platform: "ghost",
      title: "Hash maps",
      summary: "Summary",
      tags: [],
      markdown: "# Hash maps",
      html: "<h1>Hash maps</h1>",
      wordCount: 2,
      adjustments: [],
    });
    const { user, dialog } = await open();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");

    expect(within(dialog).queryByRole("button", { name: "Copy article as Markdown" })).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "Write the article" }));

    await user.click(
      await within(dialog).findByRole("button", { name: "Copy article as Markdown" }),
    );
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("# Hash maps");
    });
    await user.click(within(dialog).getByRole("button", { name: "Copy article as HTML" }));
    await waitFor(() => {
      expect(writeText).toHaveBeenLastCalledWith("<h1>Hash maps</h1>");
    });
    expect(composerApi.generateArticle).toHaveBeenCalledWith({
      jobId: JOB_ID,
      platform: "ghost",
      instructions: null,
    });
  });

  it("points Medium's import tool at the share page", async () => {
    const { user, dialog } = await open({
      article: { markdown: "# Written", html: "<h1>Written</h1>" },
    });

    expect(within(dialog).queryByRole("link", { name: /import tool/ })).not.toBeInTheDocument();
    expect(within(dialog).getByText("Create the share page first.")).toBeInTheDocument();

    await createSharePage(user);

    expect(
      await within(dialog).findByRole("link", { name: /Open Medium's import tool/ }),
    ).toHaveAttribute("href", "https://medium.com/p/import");
    expect(within(dialog).getByRole("textbox", { name: "Share page address" })).toHaveValue(
      SHARE_URL,
    );
  });
});

describe("web share with files", () => {
  it("hides the device share section when the browser cannot share files", async () => {
    const { dialog } = await open();

    expect(within(dialog).queryByRole("heading", { name: "Share from this device" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Share video file" })).toBeNull();
  });

  it("hides the section when files are refused", async () => {
    Object.defineProperty(navigator, "canShare", { value: vi.fn(() => false), configurable: true });
    const { dialog } = await open();

    expect(within(dialog).queryByRole("button", { name: "Share video file" })).toBeNull();
  });

  it("shares the portrait file and caption through the share sheet", async () => {
    const share = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "canShare", { value: vi.fn(() => true), configurable: true });
    Object.defineProperty(navigator, "share", { value: share, configurable: true });
    const fetchVideo = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(["video"], { type: "video/mp4" })),
    });
    vi.stubGlobal("fetch", fetchVideo);
    const { user, dialog } = await open();

    await user.click(await within(dialog).findByRole("button", { name: "Share video file" }));

    await waitFor(() => {
      expect(share).toHaveBeenCalledTimes(1);
    });
    expect(fetchVideo).toHaveBeenCalledWith(portrait.url, { credentials: "include" });
    const [payload] = share.mock.calls[0] as [{ files: File[]; title: string; text: string }];
    expect(payload.files).toHaveLength(1);
    expect(payload.files[0]?.type).toBe("video/mp4");
    expect(payload.title).toBe("Hash maps");
    expect(payload.text).toBe(CAPTION);
  });

  it("explains how to continue when the file cannot be loaded", async () => {
    Object.defineProperty(navigator, "canShare", { value: vi.fn(() => true), configurable: true });
    Object.defineProperty(navigator, "share", { value: vi.fn(), configurable: true });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("blocked")));
    const { user, dialog } = await open();

    await user.click(await within(dialog).findByRole("button", { name: "Share video file" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "The video could not be prepared for sharing. Download it above and share it from your files.",
    );
  });
});
