import { readdir, readFile } from "node:fs/promises";
import path from "node:path";

import {
  cliOptions,
  isLibraryDirectory,
  LIBRARIES_DIRECTORY,
  PACKAGE_DIRECTORY,
  readDevDependencies,
  renderLibraries,
} from "./build.mjs";
import { TARBALL_INTEGRITY } from "./libraries.mjs";

const LOCKFILE = path.resolve(PACKAGE_DIRECTORY, "..", "..", "pnpm-lock.yaml");

const escapeExpression = (text) => text.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&");

const committedFiles = async (directory) => {
  const files = new Map();
  const walk = async (relative) => {
    const entries = await readdir(path.join(directory, ...relative), { withFileTypes: true });
    for (const entry of entries) {
      const next = [...relative, entry.name];
      if (entry.isDirectory()) {
        await walk(next);
      } else {
        files.set(next.join("/"), await readFile(path.join(directory, ...next)));
      }
    }
  };
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    if (entry.isDirectory() && isLibraryDirectory(entry.name)) {
      await walk([entry.name]);
    }
  }
  return files;
};

const outputProblems = (expected, committed) => {
  const problems = [];
  for (const [relativePath, body] of expected) {
    const actual = committed.get(relativePath);
    if (actual === undefined) {
      problems.push(`missing ${relativePath}`);
    } else if (!actual.equals(body)) {
      problems.push(`differs ${relativePath}`);
    }
  }
  for (const relativePath of committed.keys()) {
    if (!expected.has(relativePath)) {
      problems.push(`unexpected ${relativePath}`);
    }
  }
  return problems;
};

const lockfileProblems = async () => {
  const lockfile = await readFile(LOCKFILE, "utf8");
  const versions = await readDevDependencies();
  const problems = [];
  for (const [name, integrity] of Object.entries(TARBALL_INTEGRITY)) {
    const version = versions.get(name);
    const entry = new RegExp(
      `^  '?${escapeExpression(name)}@${escapeExpression(version)}'?:\\n    resolution: \\{integrity: ([^,}]+)`,
      "mu",
    ).exec(lockfile);
    if (entry === null) {
      problems.push(`pnpm-lock.yaml has no entry for ${name}@${version}`);
    } else if (entry[1] !== integrity) {
      problems.push(
        `pnpm-lock.yaml integrity for ${name}@${version} differs from the recorded tarball`,
      );
    }
  }
  return problems;
};

const options = cliOptions();
const expected = await renderLibraries({ sourceRoot: options.source ?? PACKAGE_DIRECTORY });
const problems = [
  ...outputProblems(expected, await committedFiles(options.out ?? LIBRARIES_DIRECTORY)),
  ...(options.source === undefined ? await lockfileProblems() : []),
];
if (problems.length > 0) {
  process.stderr.write(
    `${problems.join("\n")}\nRun pnpm --filter @motionile/runtime-vendor run build.\n`,
  );
  process.exitCode = 1;
} else {
  process.stdout.write(`${expected.size} vendored runtime library files match their build\n`);
}
