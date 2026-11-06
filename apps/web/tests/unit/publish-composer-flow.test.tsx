import { configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Composer } from "@/features/publish-composer/components/composer";
import type { Platform } from "@/features/publishing/types/publishing.types";
import { ApiError } from "@/lib/api/api-error";

import { job, JOB_ID, RENDER_ID, storyboardView } from "./generation-fixtures";
import { landscape, portrait } from "./library-fixtures";
import {
  accountIds,
  devtoAccount,
  estimateFor,
  linkedinAccount,
  platformsResponse,
  PUBLICATION_ID,
  publicationFor,
  targetIdFor,
  tiktokAccount,
  tiktokLimits,
  validationFor,
  xAccount,
  youtubeAccount,
  youtubeLimits,
} from "./publish-composer-fixtures";
import { renderWithQuery } from "./render-with-query";

const composerApi = vi.hoisted(() => ({
  listPlatforms: vi.fn(),
  createPublication: vi.fn(),
  updatePublication: vi.fn(),
  validatePublication: vi.fn(),
  estimatePublication: vi.fn(),
  publishPublication: vi.fn(),
  generateCaption: vi.fn(),
  generateArticle: vi.fn(),
  renderArticle: vi.fn(),
}));
const publishingApi = vi.hoisted(() => ({
  listAccounts: vi.fn(),
  connectWithKey: vi.fn(),
  validateAccount: vi.fn(),
  disconnectAccount: vi.fn(),
  startOAuth: vi.fn(),
  getSelection: vi.fn(),
  chooseSelection: vi.fn(),
  readAccountLimits: vi.fn(),
}));
const generationApi = vi.hoisted(() => ({ getJob: vi.fn(), getStoryboard: vi.fn() }));
const libraryApi = vi.hoisted(() => ({ listRenditions: vi.fn() }));
const platformApi = vi.hoisted(() => ({ evaluatedFlags: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));

vi.mock("@/features/publish-composer/api/composer.api", () => composerApi);
vi.mock("@/features/publishing/api/publishing.api", () => publishingApi);
vi.mock("@/features/generation/api/generation.api", () => generationApi);
vi.mock("@/features/library/api/library.api", () => libraryApi);
vi.mock("@/features/platform/api/platform.api", () => platformApi);
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/features/skills/components/lazy-markdown-editor", () => ({
  LazyMarkdownEditor: ({
    id,
    labelledBy,
    value,
    onChange,
  }: {
    id: string;
    labelledBy: string;
    value: string;
    onChange: (next: string) => void;
  }) => (
    <textarea
      id={id}
      aria-labelledby={labelledBy}
      value={value}
      onChange={(event) => {
        onChange(event.target.value);
      }}
    />
  ),
}));
vi.mock("@/features/skills/components/lazy-markdown-preview", () => ({
  LazyMarkdownPreview: ({ source, label }: { source: string; label: string }) => (
    <article aria-label={label}>{source}</article>
  ),
}));

configure({ asyncUtilTimeout: 10_000 });
vi.setConfig({ testTimeout: 60_000 });

const completed = job({ status: "completed", renderId: RENDER_ID });

const setup = (options: { accounts?: unknown[]; flag?: boolean } = {}) => {
  platformApi.evaluatedFlags.mockResolvedValue({
    flags: { "publishing.enabled": options.flag ?? true },
  });
  generationApi.getJob.mockResolvedValue(completed);
  generationApi.getStoryboard.mockResolvedValue(storyboardView());
  libraryApi.listRenditions.mockResolvedValue({ items: [landscape, portrait] });
  composerApi.listPlatforms.mockResolvedValue(platformsResponse());
  publishingApi.readAccountLimits.mockImplementation((accountId: string) =>
    Promise.resolve(accountId === accountIds.tiktok ? tiktokLimits() : youtubeLimits()),
  );
  publishingApi.listAccounts.mockResolvedValue({
    items: options.accounts ?? [
      youtubeAccount,
      xAccount,
      tiktokAccount,
      devtoAccount,
      linkedinAccount,
    ],
    nextCursor: null,
  });
};

const open = async () => {
  const view = renderWithQuery(<Composer jobId={JOB_ID} />);
  await screen.findByRole("heading", { level: 2, name: "Where to publish" });
  await waitFor(() => {
    expect(libraryApi.listRenditions).toHaveBeenCalled();
  });
  await screen.findByRole("checkbox", { name: "Explainers Channel" });
  return view;
};

const target = (name: string) => within(screen.getByRole("region", { name }));

const choose = async (user: ReturnType<typeof userEvent.setup>, label: string) => {
  await user.click(await screen.findByRole("checkbox", { name: label }));
};

const platformsOf = (...platforms: Platform[]) =>
  platforms.map((platform) => ({
    id: targetIdFor(platform),
    accountId: accountIds[platform as keyof typeof accountIds],
    platform,
  }));

const reviewable = (...platforms: Platform[]) => {
  const draft = publicationFor(platformsOf(...platforms));
  composerApi.createPublication.mockResolvedValue(draft);
  composerApi.updatePublication.mockResolvedValue(draft);
  composerApi.validatePublication.mockResolvedValue(validationFor(platforms));
  composerApi.estimatePublication.mockResolvedValue(estimateFor(platforms));
  return draft;
};

const answerYouTube = async (user: ReturnType<typeof userEvent.setup>) => {
  const youtube = target("YouTube");
  await user.type(youtube.getByRole("textbox", { name: "Description" }), "How hash maps work");
  await user.click(youtube.getByRole("radio", { name: "No, this video is not made for kids" }));
};

const check = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getByRole("button", { name: "Check and estimate" }));
};

beforeEach(() => {
  vi.clearAllMocks();
  setup();
});

describe("composer gating", () => {
  it("explains that publishing is not available while the flag is off", async () => {
    setup({ flag: false });
    renderWithQuery(<Composer jobId={JOB_ID} />);

    expect(
      await screen.findByRole("heading", { name: "Publishing is not available yet" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("only offers finished videos", async () => {
    generationApi.getJob.mockResolvedValue(job({ status: "rendering" }));
    renderWithQuery(<Composer jobId={JOB_ID} />);

    expect(
      await screen.findByRole("heading", { name: "Only a finished video can be published" }),
    ).toBeInTheDocument();
  });
});

describe("target picker", () => {
  it("disables platforms that are coming soon and links to connect missing accounts", async () => {
    setup({ accounts: [youtubeAccount, linkedinAccount] });
    await open();

    const instagram = within(screen.getByRole("group", { name: /Instagram/ }));
    expect(instagram.getByText("Coming soon")).toBeInTheDocument();
    expect(instagram.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(
      within(screen.getByRole("group", { name: "X" })).getByRole("link", { name: "Connect X" }),
    ).toHaveAttribute("href", "/settings/connections");
  });

  it("does not let an account that needs reconnecting be chosen", async () => {
    await open();

    const linkedin = within(screen.getByRole("group", { name: "LinkedIn" }));
    expect(linkedin.getByRole("checkbox", { name: "Acme Learning" })).toBeDisabled();
    expect(linkedin.getByText("Needs reconnecting")).toBeInTheDocument();
    expect(linkedin.getByRole("link", { name: "Reconnect Acme Learning" })).toBeInTheDocument();
  });

  it("adds an editor per chosen account and removes it when unchecked", async () => {
    const user = userEvent.setup();
    await open();

    await choose(user, "Explainers Channel");
    await choose(user, "Explainers on X");
    expect(screen.getByRole("region", { name: "YouTube" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "X" })).toBeInTheDocument();

    await choose(user, "Explainers on X");
    expect(screen.queryByRole("region", { name: "X" })).not.toBeInTheDocument();
  });
});

describe("captions and counters", () => {
  it("counts X text with the weighted rules and the fixed link length", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers on X");
    const x = target("X");
    const text = x.getByRole("textbox", { name: "Post text" });

    expect(x.getByText("0 / 280 weighted characters")).toBeInTheDocument();
    fireEvent.change(text, { target: { value: `Hello https://example.com/${"a".repeat(60)}` } });
    expect(x.getByText("29 / 280 weighted characters")).toBeInTheDocument();

    await user.type(x.getByRole("textbox", { name: "Hashtags" }), "tides{Enter}");
    expect(x.getByText("#tides")).toBeInTheDocument();
    expect(x.getByText("37 / 280 weighted characters")).toBeInTheDocument();
  });

  it("flags text over the limit and blocks the check", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers on X");
    const x = target("X");

    fireEvent.change(x.getByRole("textbox", { name: "Post text" }), {
      target: { value: "a".repeat(285) },
    });
    expect(x.getByText("285 / 280 weighted characters, 5 over")).toBeInTheDocument();
    expect(x.getByRole("status")).toHaveTextContent("Over the limit");

    await check(user);

    expect(await x.findByText("The post text is 5 over the limit of 280.")).toBeInTheDocument();
    expect(composerApi.createPublication).not.toHaveBeenCalled();
  });

  it("counts YouTube descriptions in bytes", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");
    const youtube = target("YouTube");

    await user.type(youtube.getByRole("textbox", { name: "Description" }), "café");

    expect(youtube.getByText("5 / 5000 bytes")).toBeInTheDocument();
  });

  it("keeps hashtags within the platform maximum", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Ada Lovelace");
    const blog = target("DEV Community");
    const field = blog.getByRole("textbox", { name: "Tags" });

    for (const tag of ["one", "two", "three", "four", "five"]) {
      if (!(field as HTMLInputElement).disabled) {
        await user.type(field, `${tag}{Enter}`);
      }
    }

    expect(blog.getByText("4 of 4")).toBeInTheDocument();
    expect(field).toBeDisabled();
    expect(blog.queryByText("five")).not.toBeInTheDocument();
  });

  it("applies the master caption to every video account", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");
    await choose(user, "Explainers on X");

    await user.type(
      screen.getByRole("textbox", { name: "Text for every video platform" }),
      "Shared words",
    );
    await user.click(screen.getByRole("button", { name: "Apply to all" }));

    expect(target("YouTube").getByRole("textbox", { name: "Description" })).toHaveValue(
      "Shared words",
    );
    expect(target("X").getByRole("textbox", { name: "Post text" })).toHaveValue("Shared words");
  });

  it("fills a caption from the caption endpoint with the instructions given", async () => {
    const user = userEvent.setup();
    composerApi.generateCaption.mockResolvedValue({
      platform: "youtube",
      title: "Hash maps in 60 seconds",
      caption: "Generated description",
      hashtags: ["maps"],
      text: "Generated description\n\n#maps",
      length: 30,
      limit: 5000,
      adjustments: [],
    });
    await open();
    await choose(user, "Explainers Channel");
    const youtube = target("YouTube");

    await user.click(youtube.getByRole("button", { name: "Write YouTube caption" }));
    await user.type(screen.getByRole("textbox", { name: "Instructions (optional)" }), "Be playful");
    await user.click(screen.getByRole("button", { name: "Write caption" }));

    await waitFor(() => {
      expect(composerApi.generateCaption).toHaveBeenCalledWith({
        jobId: JOB_ID,
        platform: "youtube",
        instructions: "Be playful",
      });
    });
    expect(await youtube.findByDisplayValue("Generated description")).toBeInTheDocument();
    expect(youtube.getByRole("textbox", { name: "Video title" })).toHaveValue(
      "Hash maps in 60 seconds",
    );
    expect(youtube.getByText("#maps")).toBeInTheDocument();
  });
});

describe("platform settings", () => {
  it("requires the YouTube made-for-kids answer and has no default for it", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");
    const youtube = target("YouTube");

    expect(
      youtube.getByRole("radio", { name: "Yes, this video is made for kids" }),
    ).not.toBeChecked();
    expect(
      youtube.getByRole("radio", { name: "No, this video is not made for kids" }),
    ).not.toBeChecked();
    expect(await youtube.findByText(/Until Google has audited/)).toBeInTheDocument();

    await check(user);

    expect(
      await youtube.findByText(
        "Say whether this video is made for kids. YouTube requires an answer.",
      ),
    ).toBeInTheDocument();
    expect(composerApi.createPublication).not.toHaveBeenCalled();
  });

  it("shows the TikTok creator, offers only the creator's privacy options and no default", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainer Kid");
    const tiktok = target("TikTok");

    expect(await tiktok.findByText(/Posting to/)).toHaveTextContent(
      "Posting to Explainer Kid Official (explainerkid)",
    );
    const privacy = await tiktok.findByRole("combobox", { name: "Who can view this video" });
    await waitFor(() => {
      expect(privacy).toBeEnabled();
    });
    expect(privacy).toHaveValue("");
    expect(tiktok.getByRole("option", { name: "Choose who can view this video" })).toBeDisabled();
    expect(
      within(privacy)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Choose who can view this video", "Everyone", "Only me"]);
    expect(tiktok.getByRole("switch", { name: "Comment" })).toBeEnabled();
    expect(tiktok.getByRole("switch", { name: "Duet" })).toBeDisabled();
    expect(tiktok.getByRole("switch", { name: "Stitch" })).toBeEnabled();
    for (const toggle of ["Comment", "Duet", "Stitch"]) {
      expect(tiktok.getByRole("switch", { name: toggle })).not.toBeChecked();
    }
    expect(tiktok.getByRole("switch", { name: "Disclose commercial content" })).not.toBeChecked();

    await user.type(tiktok.getByRole("textbox", { name: "Caption" }), "Hash maps");
    await check(user);

    expect(await tiktok.findByText("Choose who can view this video.")).toBeInTheDocument();
    expect(composerApi.createPublication).not.toHaveBeenCalled();
  });

  it("handles the TikTok commercial content disclosure and its consent text", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainer Kid");
    const tiktok = target("TikTok");

    expect(screen.getByText(/By posting, you agree to TikTok's/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Branded Content Policy" })).not.toBeInTheDocument();

    await waitFor(() => {
      expect(tiktok.getByRole("combobox", { name: "Who can view this video" })).toBeEnabled();
    });
    await user.click(tiktok.getByRole("switch", { name: "Disclose commercial content" }));
    await user.selectOptions(
      tiktok.getByRole("combobox", { name: "Who can view this video" }),
      "SELF_ONLY",
    );
    await user.type(tiktok.getByRole("textbox", { name: "Caption" }), "Hash maps");
    await check(user);
    expect(
      await tiktok.findByText(
        "Choose Your brand, Branded content or both, or turn the disclosure off.",
      ),
    ).toBeInTheDocument();

    await user.click(tiktok.getByRole("checkbox", { name: "Branded content" }));
    expect(tiktok.getByRole("combobox", { name: "Who can view this video" })).toHaveValue("");
    expect(tiktok.getByRole("option", { name: "Only me" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Branded Content Policy" })).toHaveAttribute(
      "href",
      "https://www.tiktok.com/legal/page/global/bc-policy/en",
    );
    expect(screen.getByRole("link", { name: "Music Usage Confirmation" })).toHaveAttribute(
      "href",
      "https://www.tiktok.com/legal/page/global/music-usage-confirmation/en",
    );
  });

  it("asks blogs for a canonical choice and checks a custom address", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Ada Lovelace");
    const blog = target("DEV Community");

    expect(blog.getByRole("radio", { name: "Save as a draft" })).toBeChecked();
    expect(blog.getByRole("radio", { name: "No canonical link" })).toBeChecked();
    expect(blog.getByRole("switch", { name: "Embed the video in the article" })).toBeChecked();

    await user.click(blog.getByRole("radio", { name: "My own address" }));
    await user.type(
      blog.getByRole("textbox", { name: "Canonical address" }),
      "http://example.com/a",
    );
    await user.click(blog.getByRole("button", { name: "Write it myself" }));
    fireEvent.change(blog.getByRole("textbox", { name: "Article" }), {
      target: { value: "# Body" },
    });
    await check(user);

    expect(
      await blog.findByText("Enter an address that starts with https://."),
    ).toBeInTheDocument();
    expect(composerApi.createPublication).not.toHaveBeenCalled();
  });
});

describe("review, estimate and publish", () => {
  it("creates the draft, shows the estimate and publishes with an idempotency key", async () => {
    const user = userEvent.setup();
    reviewable("youtube");
    composerApi.publishPublication.mockResolvedValue(
      publicationFor(platformsOf("youtube"), { status: "publishing" }),
    );
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);

    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
    await check(user);

    expect(await screen.findByText("Every account passed the checks.")).toBeInTheDocument();
    expect(composerApi.createPublication).toHaveBeenCalledWith({
      jobId: JOB_ID,
      masterCaption: null,
      scheduledAt: null,
      timezone: expect.any(String) as string,
      targets: [
        {
          accountId: accountIds.youtube,
          aspect: "16:9",
          title: "Hash maps",
          caption: "How hash maps work",
          hashtags: [],
          settings: {
            privacy_status: "private",
            made_for_kids: false,
            category_id: "27",
            aiDisclosure: false,
          },
        },
      ],
    });
    expect(composerApi.validatePublication).toHaveBeenCalledWith(PUBLICATION_ID);
    expect(composerApi.estimatePublication).toHaveBeenCalledWith(PUBLICATION_ID);
    const estimate = screen.getByRole("table", { name: "Credits per account" });
    expect(within(estimate).getByRole("row", { name: /Total/ })).toHaveTextContent("12");
    expect(screen.getByText("You have 500 credits")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Publish now" }));

    await waitFor(() => {
      expect(composerApi.publishPublication).toHaveBeenCalledWith({
        publicationId: PUBLICATION_ID,
        idempotencyKey: expect.stringMatching(/^[0-9a-f-]{36}$/) as string,
      });
    });
    await waitFor(() => {
      expect(router.push).toHaveBeenCalledWith(`/publications/${PUBLICATION_ID}`);
    });
  });

  it("updates the same draft when checking again", async () => {
    const user = userEvent.setup();
    reviewable("youtube");
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);
    await check(user);
    await screen.findByText("Every account passed the checks.");

    await user.type(target("YouTube").getByRole("textbox", { name: "Description" }), " now");
    expect(
      await screen.findByText(
        "You changed something since the last check. Check again before publishing.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();

    await check(user);

    await screen.findByText("Every account passed the checks.");
    expect(composerApi.createPublication).toHaveBeenCalledTimes(1);
    expect(composerApi.updatePublication).toHaveBeenCalledWith(
      PUBLICATION_ID,
      expect.objectContaining({
        targets: [expect.objectContaining({ caption: "How hash maps work now" })],
      }),
    );
  });

  it("shows the problems the server found per account and blocks publishing", async () => {
    const user = userEvent.setup();
    const draft = reviewable("youtube");
    composerApi.validatePublication.mockResolvedValue(
      validationFor(["youtube"], {
        youtube: {
          code: "duration_too_long",
          message: "The video is longer than this platform allows.",
          field: "aspect",
        },
      }),
    );
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);
    await check(user);

    const list = await screen.findByRole("list", { name: "Problems with YouTube" });
    expect(within(list).getByText("The video is longer than this platform allows.")).toBeVisible();
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Fix these before publishing");
    expect(alert).toHaveTextContent("YouTube: The video is longer than this platform allows.");
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
    expect(draft.id).toBe(PUBLICATION_ID);
  });

  it("blocks publishing when the credits are not enough", async () => {
    const user = userEvent.setup();
    reviewable("youtube");
    composerApi.estimatePublication.mockResolvedValue(
      estimateFor(["youtube"], { affordable: false, availableCredits: 3 }),
    );
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);
    await check(user);

    expect(await screen.findByRole("link", { name: "Buy credits" })).toHaveAttribute(
      "href",
      "/billing/credits",
    );
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
  });

  it("explains a failed publish and keeps the same idempotency key for a retry", async () => {
    const user = userEvent.setup();
    reviewable("youtube");
    composerApi.publishPublication.mockRejectedValueOnce(
      new ApiError({
        kind: "http",
        status: 409,
        code: "idempotency_request_in_progress",
        title: "busy",
        detail: null,
      }),
    );
    composerApi.publishPublication.mockResolvedValue(
      publicationFor(platformsOf("youtube"), { status: "publishing" }),
    );
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);
    await check(user);
    await screen.findByText("Every account passed the checks.");

    await user.click(screen.getByRole("button", { name: "Publish now" }));
    await waitFor(() => {
      expect(composerApi.publishPublication).toHaveBeenCalledTimes(1);
    });
    await user.click(screen.getByRole("button", { name: "Publish now" }));
    await waitFor(() => {
      expect(composerApi.publishPublication).toHaveBeenCalledTimes(2);
    });

    const [first, second] = composerApi.publishPublication.mock.calls as [
      { idempotencyKey: string },
    ][];
    expect(first?.[0].idempotencyKey).toBe(second?.[0].idempotencyKey);
  });

  it("schedules in the browser time zone", async () => {
    const user = userEvent.setup();
    reviewable("youtube");
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);

    await user.click(screen.getByRole("radio", { name: "Schedule for later" }));
    const when = screen.getByLabelText("Date and time");
    fireEvent.change(when, { target: { value: "2099-01-01T10:00" } });
    expect(screen.getByText(/Times use your time zone: /)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Schedule publication" })).toBeDisabled();
    await check(user);

    await screen.findByText("Every account passed the checks.");
    expect(composerApi.createPublication).toHaveBeenCalledWith(
      expect.objectContaining({
        scheduledAt: new Date("2099-01-01T10:00").toISOString(),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      }),
    );
    expect(screen.getByRole("button", { name: "Schedule publication" })).toBeEnabled();
  });

  it("rejects a schedule in the past before calling the server", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);
    await user.click(screen.getByRole("radio", { name: "Schedule for later" }));
    fireEvent.change(screen.getByLabelText("Date and time"), {
      target: { value: "2020-01-01T10:00" },
    });

    await check(user);

    expect(await screen.findByText("Pick a time in the future.")).toBeInTheDocument();
    expect(composerApi.createPublication).not.toHaveBeenCalled();
  });
});

describe("blog articles", () => {
  const draft = {
    platform: "devto",
    title: "How hash maps work",
    summary: "A short tour of hash maps.",
    tags: ["datastructures", "hashmaps"],
    markdown: "# Hash maps\n\nBody",
    html: "<h1>Hash maps</h1>",
    wordCount: 3,
    adjustments: [],
  };

  it("generates the article, lets you edit it and renders the edited Markdown before checking", async () => {
    const user = userEvent.setup();
    composerApi.generateArticle.mockResolvedValue(draft);
    composerApi.renderArticle.mockResolvedValue({ html: "<h1>Edited</h1>" });
    reviewable("devto");
    await open();
    await choose(user, "Ada Lovelace");
    const blog = target("DEV Community");

    await user.click(blog.getByRole("button", { name: "Write the article" }));
    await user.click(screen.getByRole("button", { name: "Write article" }));

    await waitFor(() => {
      expect(composerApi.generateArticle).toHaveBeenCalledWith({
        jobId: JOB_ID,
        platform: "devto",
        instructions: null,
      });
    });
    const editor = await blog.findByRole("textbox", { name: "Article" });
    expect(editor).toHaveValue("# Hash maps\n\nBody");
    expect(blog.getByRole("textbox", { name: "Article title" })).toHaveValue("How hash maps work");
    expect(blog.getByRole("textbox", { name: "Summary" })).toHaveValue(
      "A short tour of hash maps.",
    );
    expect(blog.getByText("datastructures")).toBeInTheDocument();

    fireEvent.change(editor, { target: { value: "# Edited" } });
    await check(user);

    await screen.findByText("Every account passed the checks.");
    expect(composerApi.renderArticle).toHaveBeenCalledWith("# Edited");
    expect(composerApi.createPublication).toHaveBeenCalledWith(
      expect.objectContaining({
        targets: [
          expect.objectContaining({
            accountId: accountIds.devto,
            title: "How hash maps work",
            caption: "A short tour of hash maps.",
            hashtags: ["datastructures", "hashmaps"],
            article: {
              title: "How hash maps work",
              summary: "A short tour of hash maps.",
              markdown: "# Edited",
              html: "<h1>Edited</h1>",
            },
            settings: {
              status: "draft",
              embedVideo: true,
              shareAllowIndexing: false,
              aiDisclosure: true,
            },
          }),
        ],
      }),
    );
  });

  it("asks for an article before a blog target can be checked", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Ada Lovelace");

    await check(user);

    expect(await screen.findByText("Write or generate the article first.")).toBeInTheDocument();
    expect(composerApi.createPublication).not.toHaveBeenCalled();
  });
});

describe("AI disclosure", () => {
  const disclosure = (name: string) =>
    within(target(name).getByRole("group", { name: "AI disclosure" }));

  it("labels most platforms by default, leaves YouTube off for an AI-assisted video and sends the choice", async () => {
    const user = userEvent.setup();
    reviewable("youtube", "x");
    await open();
    await choose(user, "Explainers Channel");
    await choose(user, "Explainers on X");

    const youtube = disclosure("YouTube").getByRole("switch", { name: "Label as made with AI" });
    const x = disclosure("X").getByRole("switch", { name: "Label as made with AI" });
    expect(youtube).not.toBeChecked();
    expect(youtube).toBeEnabled();
    expect(youtube).toHaveAccessibleDescription(
      "Turns on YouTube's altered or synthetic content label. YouTube asks for it only for realistic content, so it is off by default for this video.",
    );
    expect(x).toBeChecked();

    await user.click(youtube);
    await user.click(x);
    await answerYouTube(user);
    await check(user);

    await screen.findByText("Every account passed the checks.");
    const request = composerApi.createPublication.mock.calls[0]?.[0] as {
      targets: { accountId: string; settings: Record<string, unknown> }[];
    };
    expect(
      request.targets.map((item) => [item.accountId, item.settings["aiDisclosure"]]),
    ).toEqual([
      [accountIds.youtube, true],
      [accountIds.x, false],
    ]);
  });

  it("locks the label on with the reason when the video contains realistic AI media", async () => {
    const user = userEvent.setup();
    generationApi.getJob.mockResolvedValue({ ...completed, aiDisclosure: "realistic_synthetic" });
    reviewable("youtube");
    await open();
    await choose(user, "Explainers Channel");

    const youtube = disclosure("YouTube").getByRole("switch", { name: "Label as made with AI" });
    expect(youtube).toBeChecked();
    expect(youtube).toBeDisabled();
    expect(
      disclosure("YouTube").getByText(
        "This video contains realistic AI-generated media, so it must be labelled as made with AI on every platform. The label cannot be turned off.",
      ),
    ).toBeVisible();

    await answerYouTube(user);
    await check(user);
    await screen.findByText("Every account passed the checks.");
    const request = composerApi.createPublication.mock.calls[0]?.[0] as {
      targets: { settings: Record<string, unknown> }[];
    };
    expect(request.targets[0]?.settings["aiDisclosure"]).toBe(true);
  });

  it("keeps the DEV article line and offers an optional caption line on LinkedIn", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Ada Lovelace");
    await choose(user, "Acme Learning");

    const devto = disclosure("DEV").getByRole("switch", {
      name: "Add a made with AI line to the article",
    });
    expect(devto).toBeChecked();
    expect(devto).toBeDisabled();
    expect(
      disclosure("DEV").getByText(
        "DEV requires articles created with AI to say so, so the disclosure line cannot be removed.",
      ),
    ).toBeVisible();
    const linkedin = disclosure("LinkedIn").getByRole("switch", {
      name: "Add a made with AI line to the post",
    });
    expect(linkedin).not.toBeChecked();
    expect(linkedin).toBeEnabled();
    expect(
      disclosure("LinkedIn").getByText(
        'Adds "Made with AI." to the end of the post. LinkedIn may also show its own label because the video carries Content Credentials.',
      ),
    ).toBeVisible();
  });

  it("locks a label the server reports as required after the check", async () => {
    const user = userEvent.setup();
    const draft = reviewable("youtube");
    const locked = {
      ...draft,
      targets: draft.targets.map((item) => ({
        ...item,
        disclosure: { required: true, applied: true, locked: true, method: "platform_field" as const },
      })),
    };
    composerApi.createPublication.mockResolvedValue(locked);
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);
    await check(user);

    await screen.findByText("Every account passed the checks.");
    const youtube = disclosure("YouTube").getByRole("switch", { name: "Label as made with AI" });
    await waitFor(() => {
      expect(youtube).toBeChecked();
    });
    expect(youtube).toBeDisabled();
    expect(
      disclosure("YouTube").getByText(
        "This platform requires the AI label for this video, so it cannot be turned off.",
      ),
    ).toBeVisible();
  });

  it("explains a refusal to remove a required label", async () => {
    const user = userEvent.setup();
    composerApi.createPublication.mockRejectedValue(
      new ApiError({
        kind: "http",
        status: 422,
        code: "disclosure_required",
        title: "required",
        detail: null,
      }),
    );
    await open();
    await choose(user, "Explainers Channel");
    await answerYouTube(user);
    await check(user);

    expect(
      await screen.findByText(
        "This video must be labelled as made with AI on this platform, so the label cannot be turned off.",
      ),
    ).toBeInTheDocument();
  });
});
