import { createHash } from "node:crypto";
import { mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

import { format, resolveConfig } from "prettier";

import { LIBRARIES, PACKAGE_LICENSES, TARBALL_INTEGRITY, VERIFIED_ON } from "./libraries.mjs";

export const PACKAGE_DIRECTORY = path.dirname(fileURLToPath(import.meta.url));
export const RUNTIME_DIRECTORY = path.resolve(
  PACKAGE_DIRECTORY,
  "..",
  "..",
  "apps",
  "server",
  "src",
  "motionile",
  "engine",
  "render",
  "runtime",
);
export const LIBRARIES_DIRECTORY = path.join(RUNTIME_DIRECTORY, "libraries");
export const LIBRARIES_ROOT = "libraries";

const TOOLING_PACKAGES = new Set(["@motionile/config", "esbuild", "eslint", "prettier"]);
const CONTENT_TYPES = {
  script: "text/javascript; charset=utf-8",
  style: "text/css; charset=utf-8",
  font: "font/woff2",
};
const LICENSE_FILE_NAMES = ["LICENSE", "LICENSE.md", "LICENSE.txt"];
const SOURCE_MAP_COMMENT = /\n\/\/# sourceMappingURL=[^\n]*\n?$/u;
const KATEX_FONT_URL = /url\(fonts\/([^)]+\.woff2)\)/gu;
const PINNED_RESOLUTION = { pinned: true };
const VENDOR_DIRECTORY = "vendor";
const MANIFEST_NAME = "manifest.json";

export const libraryDirectoryName = (library) => `${library.name}@${library.version}`;

const sha384 = (body) => createHash("sha384").update(body).digest("base64");

const packageDirectory = (sourceRoot, name) =>
  path.join(sourceRoot, "node_modules", ...name.split("/"));

const packageNameOf = (specifier) => {
  const parts = specifier.split("/");
  return specifier.startsWith("@") ? parts.slice(0, 2).join("/") : parts[0];
};

export const readDevDependencies = async () => {
  const manifest = JSON.parse(await readFile(path.join(PACKAGE_DIRECTORY, "package.json"), "utf8"));
  return new Map(Object.entries(manifest.devDependencies));
};

export const readPins = async () =>
  new Map([...(await readDevDependencies())].filter(([name]) => !TOOLING_PACKAGES.has(name)));

const requireNoCarriageReturn = (relativePath, body) => {
  if (body.includes(0x0d)) {
    throw new Error(`${relativePath} contains a carriage return and would change under git`);
  }
  return body;
};

const verifyInstalledPackages = async (sourceRoot, pins) => {
  const used = new Set(LIBRARIES.flatMap((library) => library.packages));
  for (const [name, version] of pins) {
    if (!used.has(name)) {
      throw new Error(`${name} is pinned but no library uses it`);
    }
    if (!(name in TARBALL_INTEGRITY) || !(name in PACKAGE_LICENSES)) {
      throw new Error(`${name} has no recorded tarball integrity or licence`);
    }
    const installed = JSON.parse(
      await readFile(path.join(packageDirectory(sourceRoot, name), "package.json"), "utf8"),
    );
    if (installed.version !== version) {
      throw new Error(`${name} ${installed.version} is installed but ${version} is pinned`);
    }
  }
  for (const name of used) {
    if (!pins.has(name)) {
      throw new Error(`${name} is used by a library but not pinned`);
    }
  }
};

const pinnedResolution = (sourceRoot, pins) => ({
  name: "motionile-pinned-packages",
  setup(build) {
    build.onResolve({ filter: /^[^./]/ }, async (args) => {
      if (args.pluginData === PINNED_RESOLUTION) {
        return undefined;
      }
      const name = packageNameOf(args.path);
      if (!pins.has(name)) {
        return { errors: [{ text: `${args.path} is not a pinned runtime package` }] };
      }
      const resolved = await build.resolve(args.path, {
        kind: args.kind,
        resolveDir: sourceRoot,
        pluginData: PINNED_RESOLUTION,
      });
      if (resolved.errors.length > 0) {
        return { errors: resolved.errors };
      }
      return {
        path: resolved.path,
        namespace: resolved.namespace,
        sideEffects: resolved.sideEffects,
      };
    });
  },
});

const bundle = async (esbuild, sourceRoot, pins, spec) => {
  const result = await esbuild.build({
    stdin: {
      contents: spec.entry,
      resolveDir: sourceRoot,
      sourcefile: spec.sourcefile,
      loader: "js",
    },
    absWorkingDir: sourceRoot,
    bundle: true,
    write: false,
    format: "iife",
    globalName: spec.globalName,
    platform: "browser",
    target: "esnext",
    minify: true,
    legalComments: "eof",
    charset: "ascii",
    sourcemap: false,
    treeShaking: true,
    logLevel: "silent",
    plugins: [pinnedResolution(sourceRoot, pins)],
  });
  if (result.warnings.length > 0) {
    const messages = await esbuild.formatMessages(result.warnings, { kind: "warning" });
    throw new Error(`Bundling ${spec.sourcefile} produced warnings:\n${messages.join("\n")}`);
  }
  const [output] = result.outputFiles;
  return Buffer.from(output.contents);
};

const readPackageFile = (sourceRoot, reference) =>
  readFile(path.join(packageDirectory(sourceRoot, reference.package), reference.file));

const withoutSourceMapComment = (body) =>
  Buffer.from(body.toString("utf8").replace(SOURCE_MAP_COMMENT, "\n"), "utf8");

const woff2OnlyStylesheet = (body) => {
  const rewritten = body.toString("utf8").replace(/src:([^;}]+)/gu, (_, list) => {
    const kept = list.split(",").filter((entry) => entry.includes('format("woff2")'));
    if (kept.length !== 1) {
      throw new Error("A KaTeX font face does not have exactly one woff2 source");
    }
    return `src:${kept[0]}`;
  });
  return Buffer.from(rewritten, "utf8");
};

const fontEntries = async (sourceRoot, spec) => {
  const directory = path.join(packageDirectory(sourceRoot, spec.package), spec.directory);
  const names = (await readdir(directory)).filter((name) => name.endsWith(".woff2")).sort();
  return Promise.all(
    names.map(async (name) => ({
      kind: "font",
      path: `${spec.into}/${name}`,
      body: await readFile(path.join(directory, name)),
    })),
  );
};

const requireStylesheetFonts = (files) => {
  const fonts = new Set(files.filter((file) => file.kind === "font").map((file) => file.path));
  for (const file of files.filter((entry) => entry.kind === "style")) {
    const referenced = new Set(
      [...file.body.toString("utf8").matchAll(KATEX_FONT_URL)].map((match) => `fonts/${match[1]}`),
    );
    const missing = [...referenced].filter((font) => !fonts.has(font));
    const unused = [...fonts].filter((font) => !referenced.has(font));
    if (missing.length > 0 || unused.length > 0) {
      throw new Error(
        `Stylesheet fonts do not match the shipped fonts: ${[...missing, ...unused].join(", ")}`,
      );
    }
  }
};

const vendoredFiles = async (context, library) => {
  const files = [];
  for (const spec of library.files) {
    if (spec.fontsFrom !== undefined) {
      files.push(...(await fontEntries(context.sourceRoot, spec.fontsFrom)));
    } else if (spec.bundle !== undefined) {
      const body = await bundle(context.esbuild, context.sourceRoot, context.pins, spec.bundle);
      files.push({ kind: spec.kind, path: spec.path, body });
    } else if (spec.copy !== undefined) {
      const body = withoutSourceMapComment(await readPackageFile(context.sourceRoot, spec.copy));
      files.push({ kind: spec.kind, path: spec.path, body });
    } else if (spec.katexStylesheet !== undefined) {
      const body = woff2OnlyStylesheet(
        await readPackageFile(context.sourceRoot, spec.katexStylesheet),
      );
      files.push({ kind: spec.kind, path: spec.path, body });
    } else if (spec.reference !== undefined) {
      const body = await readFile(path.join(RUNTIME_DIRECTORY, spec.reference));
      const upstream = await readPackageFile(context.sourceRoot, spec.sameAs);
      if (!body.equals(upstream)) {
        throw new Error(
          `${spec.reference} differs from ${spec.sameAs.package}/${spec.sameAs.file}`,
        );
      }
      files.push({ kind: spec.kind, path: spec.path, body, reference: spec.reference });
    }
  }
  requireStylesheetFonts(files);
  return files;
};

const licenseFileName = async (sourceRoot, name) => {
  const present = new Set(await readdir(packageDirectory(sourceRoot, name)));
  const found = LICENSE_FILE_NAMES.find((candidate) => present.has(candidate));
  if (found === undefined) {
    throw new Error(`${name} ships no licence file`);
  }
  return found;
};

const licenseEntries = async (context, library) => {
  if (library.licenseFiles !== undefined) {
    return Promise.all(
      library.licenseFiles.map(async (spec) => ({
        package: spec.package,
        body: await readFile(path.join(RUNTIME_DIRECTORY, spec.reference)),
        reference: spec.reference,
      })),
    );
  }
  const single = library.packages.length === 1;
  return Promise.all(
    library.packages.map(async (name) => {
      const fileName = await licenseFileName(context.sourceRoot, name);
      const body = await readFile(path.join(packageDirectory(context.sourceRoot, name), fileName));
      return { package: name, body, path: single ? "LICENSE" : `LICENSES/${name}` };
    }),
  );
};

const requireTextSafe = (relativePath, file) =>
  file.kind === "font" ? file.body : requireNoCarriageReturn(relativePath, file.body);

const formatJson = async (relativePath, value) => {
  const filepath = path.join(LIBRARIES_DIRECTORY, ...relativePath.split("/"));
  const options = (await resolveConfig(filepath)) ?? {};
  return format(JSON.stringify(value, null, 2), { ...options, filepath });
};

const packageEntry = (pins, name) => ({
  name,
  version: pins.get(name),
  license: PACKAGE_LICENSES[name].license,
  licenseUrl: PACKAGE_LICENSES[name].licenseUrl,
  tarballSha512: TARBALL_INTEGRITY[name],
});

const renderLibrary = async (context, library, outputs) => {
  const directory = libraryDirectoryName(library);
  const files = await vendoredFiles(context, library);
  const licenses = await licenseEntries(context, library);
  const fileEntries = files.map((file) => {
    const vendored = `${directory}/${VENDOR_DIRECTORY}/${file.path}`;
    if (file.reference === undefined) {
      outputs.set(vendored, requireTextSafe(vendored, file));
    }
    return {
      path: file.path,
      source: file.reference ?? `${LIBRARIES_ROOT}/${vendored}`,
      kind: file.kind,
      contentType: CONTENT_TYPES[file.kind],
      size: file.body.length,
      sha384: sha384(file.body),
    };
  });
  const licenseFiles = licenses.map((entry) => {
    if (entry.reference === undefined) {
      const target = `${directory}/${entry.path}`;
      outputs.set(target, requireNoCarriageReturn(target, entry.body));
    }
    return {
      package: entry.package,
      source: entry.reference ?? `${LIBRARIES_ROOT}/${directory}/${entry.path}`,
      sha384: sha384(entry.body),
    };
  });
  const manifest = {
    name: library.name,
    version: library.version,
    license: library.license,
    licenseUrl: library.licenseUrl,
    packages: [...library.packages].sort().map((name) => packageEntry(context.pins, name)),
    files: fileEntries,
    licenseFiles,
    globals: library.globals,
    exposedGlobals: library.exposedGlobals,
    adapter: library.adapter,
    capabilities: library.capabilities,
    renderCostWeight: library.renderCostWeight,
    bannedApis: [...library.bannedApis].sort(),
    determinismNotes: library.determinismNotes,
    verifiedOn: VERIFIED_ON,
    loadOrder: library.loadOrder,
  };
  const target = `${directory}/${MANIFEST_NAME}`;
  outputs.set(target, Buffer.from(await formatJson(target, manifest), "utf8"));
};

export const renderLibraries = async ({ sourceRoot = PACKAGE_DIRECTORY } = {}) => {
  const root = path.resolve(sourceRoot);
  const pins = await readPins();
  await verifyInstalledPackages(root, pins);
  const esbuild = createRequire(path.join(root, "package.json"))("esbuild");
  const context = { sourceRoot: root, pins, esbuild };
  const outputs = new Map();
  for (const library of [...LIBRARIES].sort(
    (first, second) => first.loadOrder - second.loadOrder,
  )) {
    await renderLibrary(context, library, outputs);
  }
  return new Map([...outputs].sort(([first], [second]) => (first < second ? -1 : 1)));
};

export const isLibraryDirectory = (name) => name.includes("@");

export const writeLibraries = async (outputs, outDirectory = LIBRARIES_DIRECTORY) => {
  await mkdir(outDirectory, { recursive: true });
  for (const entry of await readdir(outDirectory, { withFileTypes: true })) {
    if (entry.isDirectory() && isLibraryDirectory(entry.name)) {
      await rm(path.join(outDirectory, entry.name), { recursive: true, force: true });
    }
  }
  for (const [relativePath, body] of outputs) {
    const target = path.join(outDirectory, ...relativePath.split("/"));
    await mkdir(path.dirname(target), { recursive: true });
    await writeFile(target, body);
  }
};

export const cliOptions = () =>
  parseArgs({
    options: { source: { type: "string" }, out: { type: "string" } },
    allowPositionals: false,
  }).values;

const isEntryPoint = () =>
  process.argv[1] !== undefined && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isEntryPoint()) {
  const options = cliOptions();
  const outputs = await renderLibraries({ sourceRoot: options.source ?? PACKAGE_DIRECTORY });
  await writeLibraries(outputs, options.out ?? LIBRARIES_DIRECTORY);
  const bytes = [...outputs.values()].reduce((total, body) => total + body.length, 0);
  process.stdout.write(
    `Wrote ${outputs.size} files (${bytes} bytes) under ${options.out ?? LIBRARIES_DIRECTORY}\n`,
  );
}
