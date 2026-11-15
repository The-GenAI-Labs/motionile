import { env } from "@/config/env";

export const brandPalette = {
  ink: "#05070F",
  background: "#0E0E10",
  surface: "#16161A",
  elevated: "#1E1E23",
  border: "#2A2A30",
  mutedText: "#8A8A93",
  secondaryText: "#B4B4BC",
  text: "#F2F2F3",
  accent: "#FAFAFA",
} as const;

export const siteConfig = {
  name: "Motionile",
  title: "Motionile: AI Animated Explainer Video Generator",
  tagline: "Turn any topic into a narrated, animated explainer video.",
  description:
    "Turn any topic or question into a narrated, animated explainer video in minutes. Edit the storyboard, pick a voice and publish to YouTube, Instagram and more.",
  keywords: [
    "AI explainer video generator",
    "animated explainer video",
    "AI video maker",
    "text to video",
    "narrated explainer videos",
    "educational video maker",
    "AI voiceover video",
    "YouTube Shorts generator",
    "Instagram Reels maker",
    "motion graphics generator",
  ],
  category: "technology",
  url: env.NEXT_PUBLIC_SITE_URL,
  locale: "en_IN",
  themeColor: brandPalette.background,
  contact: {
    supportEmail: "support@motionile.com",
    billingEmail: "billing@motionile.com",
    privacyEmail: "privacy@motionile.com",
    grievanceEmail: "grievance@motionile.com",
    legalEmail: "legal@motionile.com",
  },
  social: {
    youtube: "https://www.youtube.com/@motionile",
    linkedin: "https://www.linkedin.com/company/motionile",
    x: "https://x.com/motionile",
  },
  xHandle: "@motionile",
  legal: {
    entityName: "[Legal entity name]",
    registeredAddress: "[Registered office address]",
    jurisdictionCity: "[City]",
    grievanceOfficerName: "[Grievance Officer name]",
    gstin: "[GSTIN]",
    effectiveDate: "[Effective date]",
    lastUpdated: "[Last updated date]",
  },
} as const;
