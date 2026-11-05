import { config } from "zod/v4/core";

export const disableZodCodeGeneration = (): void => {
  config({ jitless: true });
};
