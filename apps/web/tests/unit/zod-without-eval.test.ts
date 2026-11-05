import { afterEach, describe, expect, it, vi } from "vitest";

describe("zod in the browser", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("validates without generating code, so the nonce script policy reports no eval", async () => {
    const generatedSources = vi.fn();
    vi.stubGlobal(
      "Function",
      new Proxy(globalThis.Function, {
        construct(target, sources: string[]) {
          generatedSources(sources);
          return Reflect.construct(target, sources);
        },
      }),
    );

    await import("@/instrumentation-client");
    const { z } = await import("zod");
    const schema = z.object({ id: z.string(), count: z.number().int() });

    expect(schema.parse({ id: "job", count: 2 })).toEqual({ id: "job", count: 2 });
    expect(schema.safeParse({ id: 1 }).success).toBe(false);
    expect(generatedSources).not.toHaveBeenCalled();
  });
});
