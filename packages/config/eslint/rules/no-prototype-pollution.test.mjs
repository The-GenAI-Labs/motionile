import { readFileSync } from "node:fs";
import path from "node:path";

import { ESLint, RuleTester } from "eslint";
import tseslint from "typescript-eslint";
import { afterAll, describe, expect, it } from "vitest";

import motionilePlugin from "../plugin.mjs";
import noPrototypePollution from "./no-prototype-pollution.mjs";

RuleTester.afterAll = afterAll;
RuleTester.describe = describe;
RuleTester.it = it;
RuleTester.itOnly = it.only;

const ruleTester = new RuleTester({
  languageOptions: { parser: tseslint.parser },
});

const proto = [{ messageId: "proto" }];
const computedWrite = [{ messageId: "computedWrite" }];

ruleTester.run("no-prototype-pollution without type information", noPrototypePollution, {
  valid: [
    { code: "const target = {}; target.name = 1;" },
    { code: 'const target = {}; target["name"] = 1;' },
    { code: "const list = []; list[0] = 1; list[-1] = 2;" },
    { code: "const list = []; for (let i = 0; i < 3; i++) { list[i++] = i; }" },
    { code: "const source = {}; const key = 'a'; const value = source[key];" },
    { code: "const lookup = new Map(); lookup.set(key, value);" },
    { code: "const prototype = Object.getPrototypeOf(target);" },
    { code: "delete target[key];" },
  ],
  invalid: [
    { code: "target[key] = value;", errors: computedWrite },
    { code: "target[key] ||= value;", errors: computedWrite },
    { code: "target[`${key}`] = value;", errors: computedWrite },
    { code: 'target["constructor"] = value;', errors: computedWrite },
    { code: "[target[key]] = values;", errors: computedWrite },
    { code: "({ field: target[key] } = source);", errors: computedWrite },
    { code: "for (target[key] of values) {}", errors: computedWrite },
    { code: "target.__proto__ = value;", errors: proto },
    { code: 'target["__proto__"] = value;', errors: proto },
    { code: "const parent = target.__proto__;", errors: proto },
    { code: "const empty = { __proto__: null };", errors: proto },
    { code: 'const empty = { "__proto__": null };', errors: proto },
    { code: "const { __proto__: parent } = target;", errors: proto },
  ],
});

const configRoot = path.resolve(import.meta.dirname, "..", "..");
const fixtures = path.join(configRoot, "eslint", "tests", "fixtures", "prototype-pollution");

const lintFixture = async (name) => {
  const eslint = new ESLint({
    cwd: configRoot,
    ignore: false,
    overrideConfigFile: true,
    overrideConfig: [
      {
        files: ["**/*.ts"],
        languageOptions: {
          parser: tseslint.parser,
          parserOptions: {
            projectService: {
              allowDefaultProject: ["eslint/tests/fixtures/prototype-pollution/*.ts"],
            },
            tsconfigRootDir: configRoot,
          },
        },
        plugins: { motionile: motionilePlugin },
        rules: { "motionile/no-prototype-pollution": "error" },
      },
    ],
  });
  const [result] = await eslint.lintFiles([path.join(fixtures, name)]);
  return result.messages.map((message) => [message.line, message.messageId ?? message.message]);
};

describe("no-prototype-pollution with type information", () => {
  it("reports every unsafe write and __proto__ use in the invalid fixture", async () => {
    expect(await lintFixture("invalid.ts")).toEqual([
      [8, "computedWrite"],
      [9, "computedWrite"],
      [10, "computedWrite"],
      [11, "proto"],
      [12, "proto"],
      [13, "computedWrite"],
      [14, "computedWrite"],
      [15, "proto"],
      [16, "proto"],
      [19, "computedWrite"],
      [24, "computedWrite"],
    ]);
  });

  it("accepts typed keys, numeric indexes, maps and reads in the valid fixture", async () => {
    expect(await lintFixture("valid.ts")).toEqual([]);
  });

  it("keeps the fixtures free of comments so they test only this rule", () => {
    for (const name of ["invalid.ts", "valid.ts"]) {
      expect(readFileSync(path.join(fixtures, name), "utf8")).not.toMatch(/\/\/|\/\*/u);
    }
  });
});
