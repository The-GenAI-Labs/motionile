import {
  AudioLines,
  BookOpen,
  ChartColumn,
  Clapperboard,
  CreditCard,
  Flag,
  FolderTree,
  Gauge,
  History,
  Images,
  LayoutDashboard,
  Library,
  LifeBuoy,
  type LucideIcon,
  MessageSquareText,
  Music,
  Palette,
  Plug,
  PlusCircle,
  Receipt,
  ScrollText,
  Send,
  Settings,
  Shapes,
  Share2,
  Shield,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Type,
  Users,
  WandSparkles,
  Workflow,
} from "lucide-react";
import type { MetadataRoute, Route } from "next";

export type AppPath = `/${string}`;

export interface PublicLink {
  title: string;
  href: Route;
}

export interface FooterLinkGroup {
  title: string;
  links: readonly PublicLink[];
}

export interface AppNavigationAlternative {
  permission: string;
  href: AppPath;
}

export interface AppNavigationItem {
  title: string;
  href: AppPath;
  icon: LucideIcon;
  permission?: string;
  alternatives?: readonly AppNavigationAlternative[];
}

export interface AppNavigationArea {
  label: string;
  homeHref: AppPath;
  items: readonly AppNavigationItem[];
}

export interface BillingLink {
  title: string;
  href: AppPath;
}

export interface SettingsLink {
  title: string;
  href: AppPath;
}

export interface AdminBillingLink {
  title: string;
  href: AppPath;
  permission: string;
}

export type AppArea = "user" | "admin";

export const resolveNavigationItem = (
  item: AppNavigationItem,
  permissions: readonly string[],
): AppNavigationItem | null => {
  if (item.permission === undefined || permissions.includes(item.permission)) {
    return item;
  }
  const alternative = item.alternatives?.find((candidate) =>
    permissions.includes(candidate.permission),
  );
  return alternative === undefined
    ? null
    : { ...item, href: alternative.href, permission: alternative.permission };
};

export interface PublicPage {
  path: Route;
  changeFrequency: NonNullable<MetadataRoute.Sitemap[number]["changeFrequency"]>;
  priority: number;
}

export const legalLinks = [
  { title: "Terms of Service", href: "/legal/terms" },
  { title: "Privacy Policy", href: "/legal/privacy" },
  { title: "Refund and Cancellation Policy", href: "/legal/refund-policy" },
  { title: "Data Deletion", href: "/legal/data-deletion" },
] as const satisfies readonly PublicLink[];

export const publicNavigation = [
  { title: "Explore", href: "/explore" },
  { title: "Pricing", href: "/pricing" },
  { title: "About", href: "/about" },
  { title: "Contact", href: "/contact" },
] as const satisfies readonly PublicLink[];

export const footerNavigation = [
  {
    title: "Product",
    links: [
      { title: "Home", href: "/" },
      { title: "Explore", href: "/explore" },
      { title: "Pricing", href: "/pricing" },
      { title: "Claude and ChatGPT", href: "/integrations/mcp" },
    ],
  },
  {
    title: "Company",
    links: [
      { title: "About", href: "/about" },
      { title: "Contact", href: "/contact" },
    ],
  },
  { title: "Legal", links: legalLinks },
] as const satisfies readonly FooterLinkGroup[];

export const publicPages = [
  { path: "/", changeFrequency: "weekly", priority: 1 },
  { path: "/explore", changeFrequency: "weekly", priority: 0.9 },
  { path: "/pricing", changeFrequency: "monthly", priority: 0.8 },
  { path: "/integrations/mcp", changeFrequency: "monthly", priority: 0.7 },
  { path: "/about", changeFrequency: "monthly", priority: 0.6 },
  { path: "/contact", changeFrequency: "yearly", priority: 0.5 },
  { path: "/legal/terms", changeFrequency: "yearly", priority: 0.3 },
  { path: "/legal/privacy", changeFrequency: "yearly", priority: 0.3 },
  { path: "/legal/refund-policy", changeFrequency: "yearly", priority: 0.3 },
  { path: "/legal/data-deletion", changeFrequency: "yearly", priority: 0.3 },
] as const satisfies readonly PublicPage[];

export const userNavigation = {
  label: "Workspace",
  homeHref: "/dashboard",
  items: [
    { title: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
    { title: "Create", href: "/create", icon: PlusCircle },
    { title: "Library", href: "/library", icon: Library },
    { title: "Publications", href: "/publications", icon: Share2 },
    { title: "Skills", href: "/skills", icon: Sparkles },
    { title: "Brand", href: "/brand", icon: Palette },
    { title: "Knowledge", href: "/knowledge", icon: BookOpen },
    { title: "Billing", href: "/billing", icon: CreditCard },
    { title: "Settings", href: "/settings/profile", icon: Settings },
  ],
} as const satisfies AppNavigationArea;

export const settingsNavigation = [
  { title: "Profile", href: "/settings/profile" },
  { title: "Voices", href: "/settings/voices" },
  { title: "Memory", href: "/settings/memory" },
  { title: "Connections", href: "/settings/connections" },
  { title: "Integrations", href: "/settings/integrations" },
  { title: "Security", href: "/settings/security" },
] as const satisfies readonly SettingsLink[];

export const billingNavigation = [
  { title: "Overview", href: "/billing" },
  { title: "Plans", href: "/billing/plans" },
  { title: "Credits", href: "/billing/credits" },
  { title: "History", href: "/billing/history" },
] as const satisfies readonly BillingLink[];

export const adminBillingNavigation = [
  { title: "Overview", href: "/admin/billing", permission: "billing.read" },
  { title: "Products", href: "/admin/billing/products", permission: "billing.read" },
  { title: "Payments", href: "/admin/billing/payments", permission: "billing.read" },
  { title: "Orders", href: "/admin/billing/orders", permission: "billing.read" },
  { title: "Refunds", href: "/admin/billing/refunds", permission: "billing.read" },
  { title: "Subscriptions", href: "/admin/billing/subscriptions", permission: "billing.read" },
  { title: "Reconciliation", href: "/admin/billing/reconciliation", permission: "billing.read" },
  { title: "Webhooks", href: "/admin/billing/webhooks", permission: "billing.webhooks.manage" },
] as const satisfies readonly AdminBillingLink[];

export const adminPublishingNavigation = [
  { title: "Monitor", href: "/admin/publishing", permission: "publishing.read_all" },
  { title: "Statistics", href: "/admin/publishing/statistics", permission: "publishing.read_all" },
  {
    title: "Specifications",
    href: "/admin/publishing/specs",
    permission: "publishing.specs.manage",
  },
] as const satisfies readonly AdminBillingLink[];

export const adminNavigation = {
  label: "Admin",
  homeHref: "/admin",
  items: [
    { title: "Overview", href: "/admin", icon: Gauge, permission: "analytics.read" },
    { title: "Users", href: "/admin/users", icon: Users, permission: "users.read" },
    { title: "Roles", href: "/admin/roles", icon: Shield, permission: "roles.read" },
    { title: "Billing", href: "/admin/billing", icon: Receipt, permission: "billing.read" },
    { title: "Audit logs", href: "/admin/audit-logs", icon: History, permission: "audit.read" },
    { title: "Catalog", href: "/admin/catalog", icon: FolderTree, permission: "catalog.manage" },
    { title: "Music", href: "/admin/music", icon: Music, permission: "music.manage" },
    {
      title: "Render test bed",
      href: "/admin/render",
      icon: Clapperboard,
      permission: "render.testbed",
    },
    { title: "Voices", href: "/admin/voices", icon: AudioLines, permission: "voices.manage" },
    { title: "Jobs", href: "/admin/jobs", icon: Workflow, permission: "jobs.read_all" },
    {
      title: "Publishing",
      href: "/admin/publishing",
      icon: Send,
      permission: "publishing.read_all",
      alternatives: [{ permission: "publishing.specs.manage", href: "/admin/publishing/specs" }],
    },
    {
      title: "Usage statistics",
      href: "/admin/analytics/context",
      icon: ChartColumn,
      permission: "jobs.read_all",
    },
    {
      title: "Video feedback",
      href: "/admin/analytics/feedback",
      icon: MessageSquareText,
      permission: "jobs.read_all",
    },
    { title: "Prompts", href: "/admin/prompts", icon: ScrollText, permission: "prompts.manage" },
    {
      title: "System skills",
      href: "/admin/skills",
      icon: WandSparkles,
      permission: "skills.manage",
    },
    {
      title: "Skill reviews",
      href: "/admin/skill-reviews",
      icon: ShieldAlert,
      permission: "skills.manage",
    },
    {
      title: "Moderation",
      href: "/admin/moderation",
      icon: Flag,
      permission: "moderation.manage",
    },
    {
      title: "Safety reviews",
      href: "/admin/safety",
      icon: ShieldCheck,
      permission: "safety.review",
      alternatives: [{ permission: "safety.settings", href: "/admin/safety/settings" }],
    },
    { title: "Fonts", href: "/admin/fonts", icon: Type, permission: "brand.fonts.manage" },
    {
      title: "Runtime assets",
      href: "/admin/runtime-assets",
      icon: Shapes,
      permission: "runtime.assets.manage",
    },
    {
      title: "Media usage",
      href: "/admin/media-usage",
      icon: Images,
      permission: "jobs.read_all",
    },
    { title: "Support", href: "/admin/support", icon: LifeBuoy, permission: "support.read" },
    {
      title: "Integrations",
      href: "/admin/integrations",
      icon: Plug,
      permission: "integrations.manage",
    },
    { title: "Feature flags", href: "/admin/flags", icon: Sparkles, permission: "flags.manage" },
    {
      title: "Settings",
      href: "/admin/settings",
      icon: SlidersHorizontal,
      permission: "settings.read",
    },
  ],
} as const satisfies AppNavigationArea;

export const appNavigation: Record<AppArea, AppNavigationArea> = {
  user: userNavigation,
  admin: adminNavigation,
};

export const userAreaPaths = [
  ...userNavigation.items.map((item) => item.href),
  "/jobs",
  "/publish",
] as const satisfies readonly AppPath[];

export const authPaths = [
  "/login",
  "/register",
  "/verify",
  "/forgot-password",
  "/reset-password",
  "/refresh",
] as const satisfies readonly AppPath[];

export const crawlerDisallowedPaths: readonly AppPath[] = [
  adminNavigation.homeHref,
  "/api/",
  "/settings",
  "/confirm",
  "/oauth",
  ...userAreaPaths,
  ...authPaths,
];

export const isActivePath = (pathname: string, href: AppPath, homeHref: AppPath): boolean => {
  if (href === homeHref) {
    return pathname === href;
  }
  return pathname === href || pathname.startsWith(`${href}/`);
};
