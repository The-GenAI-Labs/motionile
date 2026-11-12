import "./globals.css";

import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { env } from "@/config/env";
import { siteConfig } from "@/config/site";
import { buildMetadata, TITLE_TEMPLATE } from "@/lib/seo/metadata";
import { buildSiteVerification } from "@/lib/seo/verification";

const defaultMetadata = buildMetadata({ description: siteConfig.description, path: "/" });

export const metadata: Metadata = {
  ...defaultMetadata,
  metadataBase: new URL(siteConfig.url),
  title: {
    default: siteConfig.title,
    template: TITLE_TEMPLATE,
  },
  applicationName: siteConfig.name,
  keywords: [...siteConfig.keywords],
  category: siteConfig.category,
  authors: [{ name: siteConfig.name, url: siteConfig.url }],
  creator: siteConfig.name,
  publisher: siteConfig.name,
  formatDetection: { email: false, address: false, telephone: false },
  appleWebApp: { title: siteConfig.name, statusBarStyle: "black-translucent" },
  ...buildSiteVerification(env),
};

export const viewport: Viewport = {
  themeColor: siteConfig.themeColor,
  colorScheme: "dark",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <body>{children}</body>
    </html>
  );
}
