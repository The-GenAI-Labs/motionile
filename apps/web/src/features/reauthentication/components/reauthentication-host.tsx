"use client";

import { useEffect } from "react";

import { LazyReauthenticationDialog } from "@/features/reauthentication/components/lazy-reauthentication-dialog";
import { useReauthenticationStore } from "@/features/reauthentication/store/reauthentication.store";
import { registerReauthenticationHandler } from "@/lib/auth/reauthentication";

export function ReauthenticationHost() {
  const open = useReauthenticationStore((state) => state.open);
  useEffect(
    () => registerReauthenticationHandler(() => useReauthenticationStore.getState().begin()),
    [],
  );
  return open ? <LazyReauthenticationDialog /> : null;
}
