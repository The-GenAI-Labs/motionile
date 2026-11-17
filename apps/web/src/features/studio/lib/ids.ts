const PLACEHOLDER_PREFIX = "00000000-0000-7000-8000-";
const PLACEHOLDER_PATTERN = /^00000000-0000-7000-8000-[0-9a-f]{12}$/;
const PLACEHOLDER_BYTES = 6;

export const newPlaceholderId = (): string => {
  const bytes = crypto.getRandomValues(new Uint8Array(PLACEHOLDER_BYTES));
  return `${PLACEHOLDER_PREFIX}${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
};

export const isPlaceholderId = (value: string): boolean => PLACEHOLDER_PATTERN.test(value);

const collect = (sent: unknown, applied: unknown, mapping: Map<string, string>): void => {
  if (typeof sent === "string") {
    if (typeof applied === "string" && isPlaceholderId(sent) && applied !== sent) {
      mapping.set(sent, applied);
    }
    return;
  }
  if (Array.isArray(sent)) {
    if (Array.isArray(applied)) {
      sent.forEach((item, index) => {
        collect(item, applied[index], mapping);
      });
    }
    return;
  }
  if (
    typeof sent === "object" &&
    sent !== null &&
    typeof applied === "object" &&
    applied !== null
  ) {
    const appliedEntries = new Map(Object.entries(applied));
    for (const [key, value] of Object.entries(sent)) {
      collect(value, appliedEntries.get(key), mapping);
    }
  }
};

export const assignedIds = (
  sent: readonly unknown[],
  applied: readonly unknown[],
): Map<string, string> => {
  const mapping = new Map<string, string>();
  collect(sent, applied, mapping);
  return mapping;
};

export const remapIds = <Value>(value: Value, mapping: ReadonlyMap<string, string>): Value => {
  if (mapping.size === 0) {
    return value;
  }
  const remap = (item: unknown): unknown => {
    if (typeof item === "string") {
      return mapping.get(item) ?? item;
    }
    if (Array.isArray(item)) {
      return item.map(remap);
    }
    if (typeof item === "object" && item !== null) {
      return Object.fromEntries(Object.entries(item).map(([key, entry]) => [key, remap(entry)]));
    }
    return item;
  };
  return remap(value) as Value;
};
