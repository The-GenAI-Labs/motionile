import type { DiffLine } from "@/features/skills/types/skills.types";

export const MAX_DIFF_CELLS = 4_000_000;

const splitLines = (text: string): string[] => (text === "" ? [] : text.split(/\r?\n/));

const commonPrefixLength = (before: readonly string[], after: readonly string[]): number => {
  const limit = Math.min(before.length, after.length);
  let length = 0;
  while (length < limit && before[length] === after[length]) {
    length += 1;
  }
  return length;
};

const commonSuffixLength = (
  before: readonly string[],
  after: readonly string[],
  prefix: number,
): number => {
  const limit = Math.min(before.length, after.length) - prefix;
  let length = 0;
  while (
    length < limit &&
    before[before.length - 1 - length] === after[after.length - 1 - length]
  ) {
    length += 1;
  }
  return length;
};

interface Edit {
  kind: DiffLine["kind"];
  text: string;
}

const lcsTable = (before: readonly string[], after: readonly string[]): Uint32Array => {
  const width = after.length + 1;
  const table = new Uint32Array((before.length + 1) * width);
  for (let row = before.length - 1; row >= 0; row -= 1) {
    for (let column = after.length - 1; column >= 0; column -= 1) {
      table[row * width + column] =
        before[row] === after[column]
          ? (table[(row + 1) * width + column + 1] ?? 0) + 1
          : Math.max(table[(row + 1) * width + column] ?? 0, table[row * width + column + 1] ?? 0);
    }
  }
  return table;
};

const editScript = (before: readonly string[], after: readonly string[]): Edit[] => {
  if (before.length * after.length > MAX_DIFF_CELLS) {
    return [
      ...before.map((text): Edit => ({ kind: "removed", text })),
      ...after.map((text): Edit => ({ kind: "added", text })),
    ];
  }
  const width = after.length + 1;
  const table = lcsTable(before, after);
  const edits: Edit[] = [];
  let row = 0;
  let column = 0;
  while (row < before.length && column < after.length) {
    const left = before[row] ?? "";
    if (left === after[column]) {
      edits.push({ kind: "same", text: left });
      row += 1;
      column += 1;
    } else if ((table[(row + 1) * width + column] ?? 0) >= (table[row * width + column + 1] ?? 0)) {
      edits.push({ kind: "removed", text: left });
      row += 1;
    } else {
      edits.push({ kind: "added", text: after[column] ?? "" });
      column += 1;
    }
  }
  for (; row < before.length; row += 1) {
    edits.push({ kind: "removed", text: before[row] ?? "" });
  }
  for (; column < after.length; column += 1) {
    edits.push({ kind: "added", text: after[column] ?? "" });
  }
  return edits;
};

export const diffLines = (beforeText: string, afterText: string): DiffLine[] => {
  const before = splitLines(beforeText);
  const after = splitLines(afterText);
  const prefix = commonPrefixLength(before, after);
  const suffix = commonSuffixLength(before, after, prefix);
  const middle = editScript(
    before.slice(prefix, before.length - suffix),
    after.slice(prefix, after.length - suffix),
  );
  const edits: Edit[] = [
    ...before.slice(0, prefix).map((text): Edit => ({ kind: "same", text })),
    ...middle,
    ...before.slice(before.length - suffix).map((text): Edit => ({ kind: "same", text })),
  ];
  let oldNumber = 0;
  let newNumber = 0;
  return edits.map((edit) => {
    if (edit.kind !== "added") {
      oldNumber += 1;
    }
    if (edit.kind !== "removed") {
      newNumber += 1;
    }
    return {
      kind: edit.kind,
      text: edit.text,
      oldNumber: edit.kind === "added" ? null : oldNumber,
      newNumber: edit.kind === "removed" ? null : newNumber,
    };
  });
};

export const diffSummary = (lines: readonly DiffLine[]): { added: number; removed: number } => ({
  added: lines.filter((line) => line.kind === "added").length,
  removed: lines.filter((line) => line.kind === "removed").length,
});
