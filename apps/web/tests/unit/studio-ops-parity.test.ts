import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import type * as contract from "@motionile/api-contract";
import { describe, expect, it } from "vitest";

import { type AssetFacts, normalizeDocument, StudioOpError } from "@/features/studio/lib/document";
import { applyBatch, inverseOps } from "@/features/studio/lib/ops";

interface ParityCase {
  name: string;
  document: contract.TimelineDocument;
  ops: contract.StoredOp[];
  expected?: contract.TimelineDocument;
  error?: { code: string; opIndex: number };
}

interface ParityFixture {
  schema: string;
  assets: AssetFacts[];
  cases: ParityCase[];
}

const fixture = JSON.parse(
  readFileSync(
    resolve(process.cwd(), "..", "..", "tests", "fixtures", "studio", "ops-parity.json"),
    "utf8",
  ),
) as ParityFixture;

const assets = new Map(fixture.assets.map((asset) => [asset.id, asset]));
const successes = fixture.cases.filter((item) => item.expected !== undefined);
const failures = fixture.cases.filter((item) => item.error !== undefined);

const refusalOf = (run: () => unknown): StudioOpError => {
  try {
    run();
  } catch (error) {
    if (error instanceof StudioOpError) {
      return error;
    }
    throw error;
  }
  throw new Error("the batch was applied");
};

describe("the Studio operations parity fixture", () => {
  it("is the shared studio-ops-parity@1 file with every public operation", () => {
    const names = new Set(fixture.cases.flatMap((item) => item.ops.map((op) => op.op)));

    expect(fixture.schema).toBe("studio-ops-parity@1");
    expect(fixture.cases).toHaveLength(33);
    expect([...names]).toEqual(
      expect.arrayContaining([
        "add_clip",
        "move_clip",
        "trim_clip",
        "split_clip",
        "delete_clips",
        "ripple_delete",
        "set_clip_properties",
        "set_transition",
        "add_track",
        "update_track",
        "delete_track",
        "reorder_tracks",
        "add_captions_from_transcript",
        "set_project",
      ]),
    );
  });

  it.each(successes.map((item) => [item.name, item] as const))(
    "applies %s exactly like the server",
    (_, item) => {
      const result = applyBatch(normalizeDocument(item.document), item.ops, assets);

      expect(result).toEqual(item.expected);
    },
  );

  it.each(failures.map((item) => [item.name, item] as const))(
    "refuses %s with the server code and operation index",
    (_, item) => {
      const document = normalizeDocument(item.document);
      const snapshot = structuredClone(document);

      const refusal = refusalOf(() => applyBatch(document, item.ops, assets));

      expect({ code: refusal.code, opIndex: refusal.opIndex }).toEqual(item.error);
      expect(document).toEqual(snapshot);
    },
  );

  it.each(successes.map((item) => [item.name, item] as const))("inverts %s exactly", (_, item) => {
    const before = normalizeDocument(item.document);
    const after = applyBatch(before, item.ops, assets);

    const restored = applyBatch(after, inverseOps(before, after), assets, {
      validateEach: false,
    });

    expect(restored).toEqual(before);
    expect(
      applyBatch(restored, inverseOps(after, restored), assets, { validateEach: false }),
    ).toEqual(after);
  });
});
