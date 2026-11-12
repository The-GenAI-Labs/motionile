import localFont from "next/font/local";

export const wordmarkSans = localFont({
  src: "./sora-semibold.woff2",
  weight: "600",
  style: "normal",
  display: "swap",
  variable: "--font-sora",
  fallback: ["Geist", "system-ui", "sans-serif"],
});
