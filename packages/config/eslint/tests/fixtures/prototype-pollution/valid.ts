type Field = "name" | "email";

declare const field: Field;
declare const index: number;
declare const symbolKey: unique symbol;

export const record: Record<Field, string> = { name: "", email: "" };
export const list: number[] = [];
export const bySymbol: Record<symbol, number> = {};
export const lookup = new Map<string, unknown>();

record[field] = "value";
record["name"] = "literal";
record.email = "dotted";
list[index] = 1;
list[0] = 2;
list[list.length - 1] = 3;
bySymbol[symbolKey] = 4;
lookup.set("__proto__", 5);

for (let position = 0; position < list.length; position += 1) {
  list[position] = position;
}

export const read = (source: Record<string, unknown>, key: string): unknown => source[key];

export const assign = <K extends Field>(target: Record<Field, string>, key: K, value: string) => {
  target[key] = value;
};

export const prototypeOf = Object.getPrototypeOf(record) as unknown;

export const counts: Record<Field, { count: number }> = {
  name: { count: 0 },
  email: { count: 0 },
};
counts[field].count = 1;
export const label = counts[field].count;
Reflect.set(record, field, "reflected");
Object.defineProperty(record, "name", { value: "defined" });
Object.defineProperties(record, { email: { value: "both" }, [field]: { value: "typed" } });
export const bare = Object.create(null, { size: { value: 1 } }) as unknown;
