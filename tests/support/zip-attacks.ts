import { Buffer } from "node:buffer";
import { crc32, deflateRawSync } from "node:zlib";

import { PE_BYTES, PNG_BYTES, ZIP_BYTES } from "./audio.js";

const LOCAL_HEADER = 0x04034b50;
const CENTRAL_HEADER = 0x02014b50;
const END_OF_CENTRAL = 0x06054b50;
const VERSION = 20;
const UNIX_HOST = 3;
const REGULAR_FILE_MODE = 0o100644;
const SYMLINK_MODE = 0o120777;
const DOS_DATE = 0x21;
const UTF8_FLAG = 0x0800;
const STORED = 0;
const DEFLATED = 8;
const BZIP2 = 12;
const MEBIBYTE = 1024 * 1024;
const MAX_ENTRIES = 100;

export interface RawEntry {
  name: string;
  data: Buffer;
  mode?: number;
  method?: number;
  flags?: number;
}

export interface ZipAttack {
  label: string;
  code: string;
  build: () => Buffer;
}

function body(entry: RawEntry): Buffer {
  return entry.method === DEFLATED ? deflateRawSync(entry.data) : entry.data;
}

function localHeader(entry: RawEntry, name: Buffer, stored: Buffer): Buffer {
  const header = Buffer.alloc(30);
  header.writeUInt32LE(LOCAL_HEADER, 0);
  header.writeUInt16LE(VERSION, 4);
  header.writeUInt16LE(UTF8_FLAG | (entry.flags ?? 0), 6);
  header.writeUInt16LE(entry.method ?? STORED, 8);
  header.writeUInt16LE(0, 10);
  header.writeUInt16LE(DOS_DATE, 12);
  header.writeUInt32LE(crc32(entry.data), 14);
  header.writeUInt32LE(stored.length, 18);
  header.writeUInt32LE(entry.data.length, 22);
  header.writeUInt16LE(name.length, 26);
  header.writeUInt16LE(0, 28);
  return header;
}

function centralHeader(entry: RawEntry, name: Buffer, stored: Buffer, offset: number): Buffer {
  const header = Buffer.alloc(46);
  header.writeUInt32LE(CENTRAL_HEADER, 0);
  header.writeUInt16LE((UNIX_HOST << 8) | VERSION, 4);
  header.writeUInt16LE(VERSION, 6);
  header.writeUInt16LE(UTF8_FLAG | (entry.flags ?? 0), 8);
  header.writeUInt16LE(entry.method ?? STORED, 10);
  header.writeUInt16LE(0, 12);
  header.writeUInt16LE(DOS_DATE, 14);
  header.writeUInt32LE(crc32(entry.data), 16);
  header.writeUInt32LE(stored.length, 20);
  header.writeUInt32LE(entry.data.length, 24);
  header.writeUInt16LE(name.length, 28);
  header.writeUInt32LE(((entry.mode ?? REGULAR_FILE_MODE) << 16) >>> 0, 38);
  header.writeUInt32LE(offset, 42);
  return header;
}

export function rawZip(entries: readonly RawEntry[]): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const entry of entries) {
    const name = Buffer.from(entry.name, "utf8");
    const stored = body(entry);
    const local = Buffer.concat([localHeader(entry, name, stored), name, stored]);
    centrals.push(Buffer.concat([centralHeader(entry, name, stored, offset), name]));
    locals.push(local);
    offset += local.length;
  }
  const directory = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(END_OF_CENTRAL, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, directory, end]);
}

export function skillMarkdown(name: string, layer = "domain"): string {
  return [
    "---",
    `name: ${name}`,
    "description: A harmless probe skill used to exercise archive handling.",
    "metadata:",
    "  motionile:",
    `    layer: ${layer}`,
    "---",
    "",
    "# Probe",
    "",
    "Explain one idea per scene and keep every sentence short.",
    "",
  ].join("\n");
}

function skillEntry(folder: string, name: string): RawEntry {
  return { name: `${folder}/SKILL.md`, data: Buffer.from(skillMarkdown(name)) };
}

function withSkill(name: string, extra: readonly RawEntry[]): Buffer {
  return rawZip([skillEntry(name, name), ...extra]);
}

export function benignArchive(name: string): Buffer {
  return withSkill(name, [
    { name: `${name}/reference/notes.md`, data: Buffer.from("# Notes\n\nKeep scenes calm.\n") },
  ]);
}

export function zipAttacks(name: string): ZipAttack[] {
  const file = (path: string, data: Buffer, overrides: Partial<RawEntry> = {}): RawEntry => ({
    name: `${name}/${path}`,
    data,
    ...overrides,
  });
  const text = (value: string): Buffer => Buffer.from(value);
  const manyFiles = Array.from({ length: MAX_ENTRIES + 1 }, (_, index) =>
    file(`reference/part-${index}.md`, text(`# Part ${index}\n`)),
  );
  return [
    {
      label: "an entry that climbs out of the folder with ..",
      code: "path_traversal",
      build: () =>
        withSkill(name, [{ name: `${name}/../../escape/evil.md`, data: text("# escaped\n") }]),
    },
    {
      label: "a SKILL.md placed above the archive root",
      code: "path_traversal",
      build: () => rawZip([{ name: "../SKILL.md", data: Buffer.from(skillMarkdown(name)) }]),
    },
    {
      label: "an absolute path",
      code: "path_absolute",
      build: () =>
        withSkill(name, [{ name: "/etc/cron.d/backdoor", data: text("* * * * * root id\n") }]),
    },
    {
      label: "a Windows drive path",
      code: "path_absolute",
      build: () =>
        withSkill(name, [{ name: "C:/Windows/System32/evil.md", data: text("# drive\n") }]),
    },
    {
      label: "a backslash separated traversal",
      code: "path_absolute",
      build: () =>
        withSkill(name, [{ name: `${name}\\..\\..\\evil.md`, data: text("# backslash\n") }]),
    },
    {
      label: "a symlink entry pointing at /etc/passwd",
      code: "symlink_not_allowed",
      build: () =>
        withSkill(name, [file("reference/link.md", text("/etc/passwd"), { mode: SYMLINK_MODE })]),
    },
    {
      label: "a zip bomb with a very high compression ratio under the size limit",
      code: "suspicious_compression",
      build: () =>
        withSkill(name, [
          file("reference/zeros.md", Buffer.alloc(900_000, 0x41), { method: DEFLATED }),
        ]),
    },
    {
      label: "a zip bomb that expands to tens of megabytes",
      code: "archive_too_large",
      build: () =>
        withSkill(name, [
          file("reference/huge.md", Buffer.alloc(40 * MEBIBYTE, 0x41), { method: DEFLATED }),
        ]),
    },
    {
      label: "more entries than an archive may hold",
      code: "too_many_entries",
      build: () => withSkill(name, manyFiles),
    },
    {
      label: "an archive nested inside the skill",
      code: "nested_archive",
      build: () => withSkill(name, [file("reference/inner.zip", benignArchive("inner-probe"))]),
    },
    {
      label: "a zip disguised as a markdown file",
      code: "nested_archive",
      build: () => withSkill(name, [file("reference/notes.md", ZIP_BYTES)]),
    },
    {
      label: "a scripts directory with JavaScript",
      code: "scripts_not_allowed",
      build: () => withSkill(name, [file("scripts/run.js", text("console.log('pwned');\n"))]),
    },
    {
      label: "a scripts directory with a shell script",
      code: "scripts_not_allowed",
      build: () => withSkill(name, [file("scripts/setup.sh", text("#!/bin/sh\nrm -rf /\n"))]),
    },
    {
      label: "an encrypted entry",
      code: "archive_encrypted",
      build: () => withSkill(name, [file("reference/secret.md", text("# secret\n"), { flags: 1 })]),
    },
    {
      label: "an entry with an unsupported compression method",
      code: "archive_invalid",
      build: () => withSkill(name, [file("reference/odd.md", text("# odd\n"), { method: BZIP2 })]),
    },
    {
      label: "two entries that differ only by case",
      code: "duplicate_path",
      build: () =>
        withSkill(name, [
          file("reference/Notes.md", text("# one\n")),
          file("reference/notes.md", text("# two\n")),
        ]),
    },
    {
      label: "a Windows executable named like a markdown file",
      code: "file_content_mismatch",
      build: () => withSkill(name, [file("reference/helper.md", PE_BYTES)]),
    },
    {
      label: "a PNG named like a JSON file",
      code: "file_content_mismatch",
      build: () => withSkill(name, [file("reference/data.json", PNG_BYTES)]),
    },
    {
      label: "bytes that are not a zip archive at all",
      code: "archive_invalid",
      build: () => Buffer.concat([PNG_BYTES, Buffer.alloc(512, 0x41)]),
    },
    {
      label: "an archive without a SKILL.md",
      code: "skill_md_missing",
      build: () => rawZip([file("reference/notes.md", text("# lonely\n"))]),
    },
  ];
}
