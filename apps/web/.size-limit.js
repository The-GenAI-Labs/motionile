import { readFileSync } from "node:fs";

const buildManifest = JSON.parse(
  readFileSync(new URL("./.next/build-manifest.json", import.meta.url), "utf8"),
);

const inBuild = (files) => files.map((file) => `.next/${file}`);

const routeFolder = (route) => new URL(`./.next/server/app${route}/`, import.meta.url);

const clientManifest = (route) => {
  const text = readFileSync(
    new URL("page_client-reference-manifest.js", routeFolder(route)),
    "utf8",
  );
  const assignment = text.split("\n").find((line) => line.includes("] = {"));
  return JSON.parse(assignment.slice(assignment.indexOf("] = ") + 4).replace(/;\s*$/, ""));
};

const lazyChunks = (route) =>
  Object.values(
    JSON.parse(
      readFileSync(new URL("page/react-loadable-manifest.json", routeFolder(route)), "utf8"),
    ),
  ).flatMap((entry) => entry.files);

const chunksBeyondLayout = (route, layout) => {
  const { entryJSFiles } = clientManifest(route);
  const shared = new Set(entryJSFiles[`[project]/apps/web/src/app${layout}/layout`]);
  const page = entryJSFiles[`[project]/apps/web/src/app${route}/page`];
  return [...new Set([...page.filter((file) => !shared.has(file)), ...lazyChunks(route)])];
};

export default [
  {
    name: "Shared JavaScript loaded by every page",
    path: inBuild(buildManifest.rootMainFiles),
    limit: "125 kB",
  },
  {
    name: "Polyfills for legacy browsers",
    path: inBuild(buildManifest.polyfillFiles),
    limit: "39 kB",
  },
  {
    name: "Every client JavaScript chunk",
    path: ".next/static/chunks/**/*.js",
    limit: "2810 kB",
  },
  {
    name: "Every stylesheet",
    path: ".next/static/**/*.css",
    limit: "11 kB",
  },
  {
    name: "Studio editor beyond the signed-in layout, lazy parts included",
    path: inBuild(chunksBeyondLayout("/(user)/studio/[projectId]", "/(user)")),
    limit: "95 kB",
  },
];
