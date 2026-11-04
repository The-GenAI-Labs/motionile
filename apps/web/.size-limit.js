import { readFileSync } from "node:fs";

const buildManifest = JSON.parse(
  readFileSync(new URL("./.next/build-manifest.json", import.meta.url), "utf8"),
);

const inBuild = (files) => files.map((file) => `.next/${file}`);

export default [
  {
    name: "Shared JavaScript loaded by every page",
    path: inBuild(buildManifest.rootMainFiles),
    limit: "135 kB",
  },
  {
    name: "Polyfills for legacy browsers",
    path: inBuild(buildManifest.polyfillFiles),
    limit: "40 kB",
  },
  {
    name: "Every client JavaScript chunk",
    path: ".next/static/chunks/**/*.js",
    limit: "2400 kB",
  },
  {
    name: "Every stylesheet",
    path: ".next/static/**/*.css",
    limit: "14 kB",
  },
];
