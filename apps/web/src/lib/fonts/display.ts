import localFont from "next/font/local";

export const displaySerif = localFont({
  src: "./instrument-serif-italic.woff2",
  style: "italic",
  weight: "400",
  display: "swap",
  variable: "--font-instrument-serif",
  fallback: ["Georgia", "Times New Roman", "serif"],
});
