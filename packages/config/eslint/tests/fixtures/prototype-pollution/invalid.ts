declare const untrusted: Record<string, unknown>;
declare const key: string;
declare const anyKey: unknown;
declare const pattern: `field-${string}`;

export const target: Record<string, unknown> = {};

target[key] = untrusted.value;
target[anyKey as string] = 1;
target[pattern] = 2;
target["__proto__"] = 3;
target.__proto__ = 4;
target["constructor"] = 5;
target[key] += "x";
export const literal = { __proto__: null, safe: 1 };
export const parent = Object(target).__proto__ as unknown;

for (const name in untrusted) {
  target[name] = untrusted[name];
}

export const merge = (into: Record<string, unknown>, from: Record<string, unknown>) => {
  for (const [field, value] of Object.entries(from)) {
    into[field] = value;
  }
};
