import { Buffer } from "node:buffer";

import { expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import { Creator, type JobProblem } from "../../support/generation.js";
import { SKILL_ZIP_TYPE } from "../../support/skill-archive.js";
import {
  containsAny,
  importSkillArchive,
  postMultipart,
  skillName,
  textPart,
  type ValidationReport,
} from "../../support/workspace-api.js";
import { benignArchive, zipAttacks } from "../../support/zip-attacks.js";

const MEBIBYTE = 1024 * 1024;
const OVERSIZE_BYTES = 6 * MEBIBYTE;
const SERVER_DETAILS = ["Traceback", "/app/", "zipfile", "BadZipFile", ".py"];
const probeName = skillName("probe");
const ATTACKS = zipAttacks(probeName);
const HALF = Math.ceil(ATTACKS.length / 2);

let validator: Creator;
let firstImporter: Creator;
let secondImporter: Creator;
let uploader: Creator;

async function skillCount(user: Creator): Promise<number> {
  const listed = (await (await user.call("GET", "/v1/skills?limit=100")).json()) as {
    items: unknown[];
  };
  return listed.items.length;
}

test.describe.configure({ mode: "serial", timeout: 180000 });

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext();
  validator = await Creator.signup(request);
  firstImporter = await Creator.signup(request);
  secondImporter = await Creator.signup(request);
  uploader = await Creator.signup(request);
});

test("a well formed archive is reported as valid so the attacks below fail for their own reasons", async () => {
  const response = await importSkillArchive(
    validator,
    benignArchive(skillName("control")),
    "/v1/skills/validate",
  );

  expect(response.status(), await response.text()).toBe(200);
  const report = (await response.json()) as ValidationReport;
  expect(report.valid).toBe(true);
  expect(report.errors).toEqual([]);
});

for (const attack of ATTACKS) {
  test(`validating ${attack.label} reports ${attack.code} and saves nothing`, async () => {
    const response = await importSkillArchive(validator, attack.build(), "/v1/skills/validate");

    expect(response.status(), await response.text()).toBe(200);
    const report = (await response.json()) as ValidationReport;
    expect(report.valid).toBe(false);
    expect(report.errors.map((error) => error.code)).toContain(attack.code);
    expect(containsAny(JSON.stringify(report), SERVER_DETAILS)).toEqual([]);
    expect(await skillCount(validator)).toBe(0);
  });
}

ATTACKS.forEach((attack, index) => {
  test(`importing ${attack.label} answers 422 skill_invalid with ${attack.code} and creates no skill`, async () => {
    const importer = index < HALF ? firstImporter : secondImporter;

    const response = await importSkillArchive(importer, attack.build());

    await expectProblem(response, 422, "skill_invalid");
    const problem = (await response.json()) as JobProblem;
    expect(problem.errors?.map((error) => error.type)).toContain(attack.code);
    expect(containsAny(JSON.stringify(problem), SERVER_DETAILS)).toEqual([]);
    expect(await skillCount(importer)).toBe(0);
  });
});

for (const path of ["/v1/skills/import", "/v1/skills/validate"]) {
  test(`${path} refuses a body above the size limit with 413 skill_upload_too_large`, async () => {
    const response = await importSkillArchive(uploader, Buffer.alloc(OVERSIZE_BYTES, 0x41), path);

    await expectProblem(response, 413, "skill_upload_too_large");
    expect(await skillCount(uploader)).toBe(0);
  });

  test(`${path} refuses a request without a file part`, async () => {
    const response = await postMultipart(uploader, path, {
      note: textPart("note.txt", "no archive here"),
    });

    expect(response.status()).toBe(422);
    expect(await skillCount(uploader)).toBe(0);
  });

  test(`${path} refuses an extra part next to the archive`, async () => {
    const response = await postMultipart(uploader, path, {
      file: {
        name: "skill.zip",
        mimeType: SKILL_ZIP_TYPE,
        buffer: benignArchive(skillName("extra")),
      },
      owner: textPart("owner.txt", "someone-else"),
    });

    await expectProblem(response, 422, "validation_failed");
    expect(await skillCount(uploader)).toBe(0);
  });

  test(`${path} refuses a JSON body in place of an archive`, async () => {
    const response = await uploader.call("POST", path, { file: "not an archive" });

    await expectProblem(response, 422, "validation_failed");
  });
}

test("an archive uploaded under a traversal filename is stored under the name inside SKILL.md only", async () => {
  const name = skillName("named");
  const response = await postMultipart(uploader, "/v1/skills/import", {
    file: {
      name: "../../../../tmp/evil.zip",
      mimeType: "text/html",
      buffer: benignArchive(name),
    },
  });

  expect(response.status(), await response.text()).toBe(201);
  const body = await response.text();
  expect((JSON.parse(body) as { skill: { slug: string } }).skill.slug).toBe(name);
  expect(containsAny(body, ["evil", "/tmp", "../"])).toEqual([]);
});
