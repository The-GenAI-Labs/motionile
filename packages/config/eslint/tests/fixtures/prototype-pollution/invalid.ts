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

export const nested: Record<string, Record<string, unknown>> = {};
nested[key].value = 6;
nested[key]["value"] = 7;
nested[key].deeper = { inner: 8 };
Reflect.set(target, key, 9);
Object.defineProperty(target, key, { value: 10 });
Reflect.defineProperty(target, anyKey as string, { value: 11 });
Object.defineProperties(target, untrusted as PropertyDescriptorMap);
Object.defineProperties(target, { [key]: { value: 12 } });
export const created = Object.create(null, untrusted as PropertyDescriptorMap) as unknown;
