"use client";

import dynamic from "next/dynamic";

export const LazyReauthenticationDialog = dynamic(
  () =>
    import("@/features/reauthentication/components/reauthentication-dialog").then(
      (module) => module.ReauthenticationDialog,
    ),
  { ssr: false },
);
