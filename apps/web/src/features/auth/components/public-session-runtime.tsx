"use client";

import { useEffect } from "react";

import { followAuthBroadcasts } from "@/lib/auth/broadcast-redirects";

export function PublicSessionRuntime() {
  useEffect(() => followAuthBroadcasts(), []);
  return null;
}
