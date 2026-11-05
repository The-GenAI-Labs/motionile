"use client";

import { useEffect } from "react";

import { followAuthBroadcasts } from "@/lib/auth/broadcast-redirects";
import { getQueryClient } from "@/lib/query/query-client";

export function SessionRuntime() {
  useEffect(
    () =>
      followAuthBroadcasts(() => {
        getQueryClient().clear();
      }),
    [],
  );
  return null;
}
