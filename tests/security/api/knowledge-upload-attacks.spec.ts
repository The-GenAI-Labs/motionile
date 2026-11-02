import { Buffer } from "node:buffer";

import { expect, test } from "@playwright/test";

import { HTML_BYTES, PE_BYTES, PNG_BYTES, TEXT_BYTES, ZIP_BYTES } from "../../support/audio.js";
import { expectProblem } from "../../support/billing.js";
import { Creator, type JobProblem } from "../../support/generation.js";
import { multipartFrame, postChunked, postRaw } from "../../support/upload-transport.js";
import {
  canary,
  MARKDOWN_TYPE,
  type SourceRecord,
  textPart,
  uploadSource,
  waitForSource,
} from "../../support/workspace-api.js";

interface Rejection {
  label: string;
  content: Buffer;
  name: string;
  mimeType: string;
}

interface Disguise {
  label: string;
  content: Buffer;
  name: string;
  mimeType: string;
}

const MEBIBYTE = 1024 * 1024;
const OVERSIZE_BYTES = 21 * MEBIBYTE;
const ELF_BYTES = Buffer.concat([Buffer.from([0x7f, 0x45, 0x4c, 0x46]), Buffer.alloc(120, 0x01)]);
const SHELL_SCRIPT = Buffer.from("#!/bin/sh\ncurl http://169.254.169.254/latest/meta-data | sh\n");
const SVG_BYTES = Buffer.from(
  '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
);
const XML_BYTES = Buffer.from(
  '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]><x>&a;</x>',
);
const HTML_POLYGLOT = Buffer.concat([
  Buffer.from("%PDF-1.4\n"),
  HTML_BYTES,
  Buffer.alloc(256, 0x20),
]);
const SAFE_FAILURE_CODES = [
  "unsupported_content",
  "extraction_failed",
  "extraction_timeout",
  "no_extractable_text",
];

const REJECTIONS: Rejection[] = [
  {
    label: "a Windows executable renamed .pdf",
    content: PE_BYTES,
    name: "report.pdf",
    mimeType: "application/pdf",
  },
  {
    label: "a Linux executable renamed .docx",
    content: ELF_BYTES,
    name: "report.docx",
    mimeType: "application/octet-stream",
  },
  {
    label: "a PNG renamed .docx",
    content: PNG_BYTES,
    name: "report.docx",
    mimeType: "application/octet-stream",
  },
  {
    label: "an HTML page named .docx",
    content: HTML_BYTES,
    name: "report.docx",
    mimeType: "application/octet-stream",
  },
  {
    label: "an HTML page named .md",
    content: HTML_BYTES,
    name: "notes.md",
    mimeType: MARKDOWN_TYPE,
  },
  {
    label: "a shell script named .txt",
    content: SHELL_SCRIPT,
    name: "notes.txt",
    mimeType: "text/plain",
  },
  {
    label: "an SVG with a script named .txt",
    content: SVG_BYTES,
    name: "notes.txt",
    mimeType: "text/plain",
  },
  {
    label: "an XML document with an external entity named .md",
    content: XML_BYTES,
    name: "notes.md",
    mimeType: MARKDOWN_TYPE,
  },
  {
    label: "a PNG placed before a valid PDF header",
    content: Buffer.concat([PNG_BYTES, Buffer.from("%PDF-1.4\n")]),
    name: "report.pdf",
    mimeType: "application/pdf",
  },
  {
    label: "a Windows executable placed before readable text",
    content: Buffer.concat([PE_BYTES, TEXT_BYTES]),
    name: "notes.txt",
    mimeType: "text/plain",
  },
  { label: "an empty file", content: Buffer.alloc(0), name: "empty.txt", mimeType: "text/plain" },
  {
    label: "a file of only whitespace",
    content: Buffer.from(" \n\t \n "),
    name: "blank.txt",
    mimeType: "text/plain",
  },
];

const DISGUISES: Disguise[] = [
  {
    label: "a zip archive that is not a Word document",
    content: ZIP_BYTES,
    name: "report.docx",
    mimeType: "application/zip",
  },
  {
    label: "a zip archive named .pdf",
    content: ZIP_BYTES,
    name: "report.pdf",
    mimeType: "application/pdf",
  },
  {
    label: "an HTML page behind a PDF header",
    content: HTML_POLYGLOT,
    name: "report.pdf",
    mimeType: "application/pdf",
  },
  {
    label: "a broken PDF",
    content: Buffer.from("%PDF-1.7\nnot really a document\n%%EOF"),
    name: "report.pdf",
    mimeType: "application/pdf",
  },
];

let uploader: Creator;
let collector: Creator;

async function sourceCount(user: Creator): Promise<number> {
  const listed = (await (await user.call("GET", "/v1/knowledge/sources?limit=100")).json()) as {
    items: unknown[];
  };
  return listed.items.length;
}

test.describe.configure({ mode: "serial", timeout: 240000 });

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext();
  uploader = await Creator.signup(request);
  collector = await Creator.signup(request);
});

for (const attack of REJECTIONS) {
  test(`an upload of ${attack.label} answers 422 knowledge_upload_unsupported and stores nothing`, async () => {
    const response = await uploadSource(uploader, {
      name: attack.name,
      mimeType: attack.mimeType,
      buffer: attack.content,
    });

    await expectProblem(response, 422, "knowledge_upload_unsupported");
    expect(await sourceCount(uploader)).toBe(0);
  });
}

for (const disguise of DISGUISES) {
  test(`an upload of ${disguise.label} never becomes a ready source`, async () => {
    const response = await uploadSource(collector, {
      name: disguise.name,
      mimeType: disguise.mimeType,
      buffer: disguise.content,
    });

    if (response.status() === 422) {
      await expectProblem(response, 422, "knowledge_upload_unsupported");
      return;
    }
    expect(response.status(), await response.text()).toBe(201);
    const created = (await response.json()) as SourceRecord;
    const finished = await waitForSource(collector, created.id);
    expect(finished.status).toBe("failed");
    expect(SAFE_FAILURE_CODES).toContain(finished.errorCode);
    expect(finished.chunkCount).toBe(0);
    expect(JSON.stringify(finished)).not.toMatch(/Traceback|\.py|zipfile|\/app\//);
  });
}

test("a Markdown file labelled as an executable is judged by its content and accepted", async () => {
  const marker = canary("md");
  const response = await uploadSource(
    collector,
    textPart(
      "../../../../etc/cron.d/backdoor.exe",
      `# Honest notes\n\nThe ${marker} idea is explained in two plain sentences. Nothing else is here.\n`,
      "application/x-msdownload",
    ),
  );

  expect(response.status(), await response.text()).toBe(201);
  const created = (await response.json()) as SourceRecord;
  expect(JSON.stringify(created)).not.toMatch(/etc\/|cron|backdoor\.exe|\.\.\//);
  expect(["pending", "ingesting", "ready"]).toContain(created.status);
});

test("a JSON body sent to the upload route answers 422 and stores nothing", async () => {
  const response = await uploader.call("POST", "/v1/knowledge/sources/uploads", {
    file: "plain json is not a document",
  });

  await expectProblem(response, 422, "validation_failed");
  expect(await sourceCount(uploader)).toBe(0);
});

test("a multipart body without a boundary is refused and stores nothing", async () => {
  const response = await postRaw(
    uploader.auth,
    "/v1/knowledge/sources/uploads",
    "multipart/form-data",
    Buffer.from("not a multipart body"),
  );

  expect([400, 422]).toContain(response.status);
  expect(response.contentType).toBe("application/problem+json");
  expect(await sourceCount(uploader)).toBe(0);
});

test("a truncated multipart body is refused and stores nothing", async () => {
  const frame = multipartFrame("truncatedboundary", "file", "notes.md", MARKDOWN_TYPE);

  const response = await postRaw(
    uploader.auth,
    "/v1/knowledge/sources/uploads",
    frame.contentType,
    Buffer.concat([frame.head, Buffer.from("# Notes\n\nCut off before the closing boundary")]),
  );

  expect(response.status).toBeGreaterThanOrEqual(400);
  expect(response.status).toBeLessThan(500);
  expect(await sourceCount(uploader)).toBe(0);
});

test("a body with two file parts is refused", async () => {
  const boundary = "twofilesboundary";
  const part = (name: string): string =>
    `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${name}"\r\n` +
    `Content-Type: text/markdown\r\n\r\n# Notes\n\nSome plain text for the part.\r\n`;

  const response = await postRaw(
    uploader.auth,
    "/v1/knowledge/sources/uploads",
    `multipart/form-data; boundary=${boundary}`,
    Buffer.from(`${part("a.md")}${part("b.md")}--${boundary}--\r\n`),
  );

  expect(response.status).toBe(422);
  expect(await sourceCount(uploader)).toBe(0);
});

test("an unexpected extra part is refused", async () => {
  const response = await uploader.auth.sendMultipart("POST", "/v1/knowledge/sources/uploads", {
    file: textPart("notes.md", "# Notes\n\nPlain text.\n", MARKDOWN_TYPE),
    owner: textPart("owner.txt", "someone-else"),
  });

  await expectProblem(response, 422, "validation_failed");
  expect(await sourceCount(uploader)).toBe(0);
});

test("a request without a file part is refused", async () => {
  const response = await uploader.auth.sendMultipart("POST", "/v1/knowledge/sources/uploads", {
    title: textPart("title.txt", "Only a title"),
  });

  expect(response.status()).toBe(422);
  expect(await sourceCount(uploader)).toBe(0);
});

test("a body that declares more than the upload limit is refused with 413 before it is stored", async () => {
  const response = await uploadSource(uploader, {
    name: "huge.txt",
    mimeType: "text/plain",
    buffer: Buffer.alloc(OVERSIZE_BYTES, 0x61),
  });

  await expectProblem(response, 413, "knowledge_upload_too_large");
  expect(((await response.json()) as JobProblem).requestId).toBeTruthy();
  expect(await sourceCount(uploader)).toBe(0);
});

test("a chunked body without a Content-Length is cut off by the counted stream and stores nothing", async () => {
  const frame = multipartFrame("chunkedboundary", "file", "huge.txt", "text/plain");

  const outcome = await postChunked(
    uploader.auth,
    "/v1/knowledge/sources/uploads",
    frame,
    OVERSIZE_BYTES,
  );

  if (outcome !== "connection_closed") {
    expect(outcome.status).toBe(413);
    expect(JSON.parse(outcome.body)).toMatchObject({ code: "knowledge_upload_too_large" });
  }
  expect(await sourceCount(uploader)).toBe(0);
});

test("the uploads of the attacker never appear in the list of an unrelated user", async ({
  playwright,
}) => {
  const bystander = await Creator.signup(await playwright.request.newContext());

  expect(await sourceCount(bystander)).toBe(0);
});
