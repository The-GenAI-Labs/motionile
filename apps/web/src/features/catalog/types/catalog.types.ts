import type { zCatalogTopicResponse } from "@motionile/api-contract";
import type { z } from "zod";

export type CatalogTopic = z.infer<typeof zCatalogTopicResponse>;
