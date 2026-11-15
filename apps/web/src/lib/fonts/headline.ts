import localFont from "next/font/local";

export const headlineDisplay = localFont({
  src: "./bricolage-grotesque-variable.woff2",
  weight: "200 800",
  style: "normal",
  display: "swap",
  variable: "--font-bricolage",
});
