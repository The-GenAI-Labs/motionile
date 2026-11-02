import {
  AtSignIcon,
  BriefcaseIcon,
  ClapperboardIcon,
  CodeXmlIcon,
  FeatherIcon,
  GhostIcon,
  GlobeIcon,
  MessageCircleIcon,
  MessagesSquareIcon,
  MonitorPlayIcon,
  MusicIcon,
  RssIcon,
} from "lucide-react";

import type {
  KeyField,
  Platform,
  PlatformInfo,
  PlatformKind,
  PlatformVariant,
} from "@/features/publishing/types/publishing.types";

export const GLOBAL_PUBLISHING_FLAG = "publishing.enabled";
export const DEFAULT_VARIANT = "default";
export const PAGES_VARIANT = "pages";

export const platformFlagKey = (platform: Platform): string => `publishing.${platform}`;

export const platformKindLabels = {
  video: "Video platforms",
  social: "Social networks",
  blog: "Blogs and articles",
} as const satisfies Record<PlatformKind, string>;

export const platformKindDescriptions = {
  video: "Short and long video destinations.",
  social: "Posts with your video for your profile, Page or feed.",
  blog: "Articles that embed your video and the written explanation.",
} as const satisfies Record<PlatformKind, string>;

export const platformKinds = ["video", "social", "blog"] as const satisfies readonly PlatformKind[];

const defaultVariants: readonly PlatformVariant[] = [{ id: DEFAULT_VARIANT, label: "Connect" }];

const siteUrlField: KeyField = {
  name: "site_url",
  label: "Site address",
  kind: "url",
  placeholder: "https://example.com",
  hint: "The public https address of your site, including any subfolder it lives in.",
  autoComplete: "off",
  maxLength: 255,
  required: true,
};

export const platformInfo = {
  youtube: {
    id: "youtube",
    name: "YouTube",
    kind: "video",
    method: "oauth",
    icon: MonitorPlayIcon,
    summary: "Upload finished videos to your channel.",
    access:
      "Uploads the videos you choose to publish, sets their thumbnails, and reads your channel name and upload status. Motionile cannot edit or delete other videos.",
    note: "Videos may be limited to private while Motionile's YouTube API review is pending.",
    variants: defaultVariants,
    keyForm: null,
  },
  tiktok: {
    id: "tiktok",
    name: "TikTok",
    kind: "video",
    method: "oauth",
    icon: MusicIcon,
    summary: "Post short videos to your TikTok account.",
    access:
      "Reads your TikTok name and avatar and posts the videos you choose to publish, with the privacy and interaction options you select.",
    note: "Posts may be limited to private viewing while Motionile's TikTok review is pending.",
    variants: defaultVariants,
    keyForm: null,
  },
  instagram: {
    id: "instagram",
    name: "Instagram",
    kind: "video",
    method: "oauth",
    icon: ClapperboardIcon,
    summary: "Publish Reels to your Instagram professional account.",
    access:
      "Reads your Instagram username and profile picture and publishes the Reels you choose to publish.",
    note: "Needs an Instagram professional account (Business or Creator). Personal accounts cannot be connected.",
    variants: defaultVariants,
    keyForm: null,
  },
  facebook: {
    id: "facebook",
    name: "Facebook Pages",
    kind: "social",
    method: "oauth",
    icon: MessagesSquareIcon,
    summary: "Post videos to a Facebook Page you manage.",
    access:
      "Lists the Pages you manage so you can choose one, and publishes the videos you choose to publish to that Page. Your personal profile is not used.",
    note: null,
    variants: defaultVariants,
    keyForm: null,
  },
  linkedin: {
    id: "linkedin",
    name: "LinkedIn",
    kind: "social",
    method: "oauth",
    icon: BriefcaseIcon,
    summary: "Share videos on your profile or a Company Page.",
    access:
      "Reads your LinkedIn name and publishes the posts you choose to publish. Company Pages additionally let Motionile list the Pages you administer.",
    note: null,
    variants: [
      { id: DEFAULT_VARIANT, label: "Profile" },
      { id: PAGES_VARIANT, label: "Company Pages" },
    ],
    keyForm: null,
  },
  threads: {
    id: "threads",
    name: "Threads",
    kind: "social",
    method: "oauth",
    icon: AtSignIcon,
    summary: "Post your video to your Threads profile.",
    access: "Reads your Threads profile and publishes the posts you choose to publish.",
    note: null,
    variants: defaultVariants,
    keyForm: null,
  },
  x: {
    id: "x",
    name: "X",
    kind: "social",
    method: "oauth",
    icon: MessageCircleIcon,
    summary: "Post your video and caption to X.",
    access:
      "Reads your X handle and publishes the posts you choose to publish. Motionile does not read timelines, follow, like or send messages.",
    note: "Posting to X can cost extra credits per post.",
    variants: defaultVariants,
    keyForm: null,
  },
  blogger: {
    id: "blogger",
    name: "Blogger",
    kind: "blog",
    method: "oauth",
    icon: RssIcon,
    summary: "Publish articles with your video to a Blogger blog.",
    access:
      "Lists the blogs you can write to so you can choose one, and creates the posts you choose to publish. It is a separate permission from YouTube.",
    note: null,
    variants: defaultVariants,
    keyForm: null,
  },
  devto: {
    id: "devto",
    name: "DEV Community",
    kind: "blog",
    method: "key",
    icon: CodeXmlIcon,
    summary: "Publish articles to your DEV Community account.",
    access:
      "Uses an API key you create to read your DEV profile and create the articles you choose to publish.",
    note: null,
    variants: defaultVariants,
    keyForm: {
      helpUrl: "https://dev.to/settings/extensions",
      helpLabel: "Open DEV extension settings",
      steps: [
        "Sign in to DEV and open Settings, then Extensions.",
        "Under DEV API Keys, type a description such as Motionile.",
        "Choose Generate API Key and copy the key that appears.",
      ],
      fields: [
        {
          name: "api_key",
          label: "API key",
          kind: "secret",
          placeholder: "Paste your DEV API key",
          hint: "Motionile stores it encrypted and never shows it again.",
          autoComplete: "off",
          maxLength: 256,
          required: true,
        },
      ],
    },
  },
  hashnode: {
    id: "hashnode",
    name: "Hashnode",
    kind: "blog",
    method: "key",
    icon: FeatherIcon,
    summary: "Publish articles to your Hashnode publication.",
    access:
      "Uses a personal access token you create to read your Hashnode profile and publish the articles you choose to publish.",
    note: "Hashnode's API currently requires the publication to be on a paid Hashnode Pro plan.",
    variants: defaultVariants,
    keyForm: {
      helpUrl: "https://hashnode.com/settings/developer",
      helpLabel: "Open Hashnode developer settings",
      steps: [
        "Sign in to Hashnode and open your account settings, then Developer.",
        "Under API tokens, generate a new personal access token.",
        "Copy the token. It gives full write access, so create a dedicated one for Motionile.",
      ],
      fields: [
        {
          name: "api_key",
          label: "Personal access token",
          kind: "secret",
          placeholder: "Paste your Hashnode token",
          hint: "Motionile stores it encrypted and never shows it again.",
          autoComplete: "off",
          maxLength: 256,
          required: true,
        },
        {
          name: "publication_id",
          label: "Publication ID (optional)",
          kind: "text",
          placeholder: "Leave empty if you have one publication",
          hint: "Only needed when your account owns several publications. If it is missing, the error lists the IDs Motionile found.",
          autoComplete: "off",
          maxLength: 64,
          required: false,
        },
      ],
    },
  },
  wordpress: {
    id: "wordpress",
    name: "WordPress",
    kind: "blog",
    method: "key",
    icon: GlobeIcon,
    summary: "Publish articles to your own WordPress site.",
    access:
      "Uses an application password you create to read your WordPress profile and create the posts you choose to publish. Your account password is never used.",
    note: "Your site must use https and allow the WordPress REST API.",
    variants: defaultVariants,
    keyForm: {
      helpUrl:
        "https://make.wordpress.org/core/2020/11/05/application-passwords-integration-guide/",
      helpLabel: "Read about application passwords",
      steps: [
        "Sign in to your site's wp-admin and open Users, then Profile.",
        "Scroll to Application Passwords, type a name such as Motionile and choose Add New Application Password.",
        "Copy the password right away. WordPress shows it only once.",
      ],
      fields: [
        siteUrlField,
        {
          name: "username",
          label: "WordPress username",
          kind: "text",
          placeholder: "your-username",
          hint: "The username you sign in with on this site.",
          autoComplete: "username",
          maxLength: 100,
          required: true,
        },
        {
          name: "application_password",
          label: "Application password",
          kind: "secret",
          placeholder: "xxxx xxxx xxxx xxxx xxxx xxxx",
          hint: "Spaces are fine. Motionile stores it encrypted and never shows it again.",
          autoComplete: "off",
          maxLength: 128,
          required: true,
        },
      ],
    },
  },
  ghost: {
    id: "ghost",
    name: "Ghost",
    kind: "blog",
    method: "key",
    icon: GhostIcon,
    summary: "Publish articles to your Ghost site.",
    access:
      "Uses a custom integration's Admin API key to create the posts you choose to publish. Motionile does not read your members.",
    note: "Your site must use https.",
    variants: defaultVariants,
    keyForm: {
      helpUrl: "https://docs.ghost.org/admin-api",
      helpLabel: "Read the Ghost Admin API guide",
      steps: [
        "Open Ghost Admin and go to Settings, then Integrations.",
        "Choose Add custom integration, name it Motionile and create it.",
        "Copy the Admin API key, which looks like an ID and a secret separated by a colon.",
      ],
      fields: [
        {
          ...siteUrlField,
          hint: "The API URL shown on the custom integration page in Ghost Admin. Include any subfolder.",
        },
        {
          name: "admin_api_key",
          label: "Admin API key",
          kind: "secret",
          placeholder: "id:secret",
          hint: "Motionile stores it encrypted and never shows it again.",
          autoComplete: "off",
          maxLength: 200,
          required: true,
          format: {
            pattern: /^[^:\s]+:[^:\s]+$/,
            message: "The Admin API key has an ID and a secret separated by a colon.",
          },
        },
      ],
    },
  },
} as const satisfies Record<Platform, PlatformInfo>;

export const platformList: readonly PlatformInfo[] = Object.values(platformInfo);

export const platformsOfKind = (kind: PlatformKind): readonly PlatformInfo[] =>
  platformList.filter((platform) => platform.kind === kind);

export const platformName = (platform: Platform): string => platformInfo[platform].name;

export const variantForAccount = (platform: Platform, accountType: string | null): string =>
  platform === "linkedin" && accountType === "organization" ? PAGES_VARIANT : DEFAULT_VARIANT;
