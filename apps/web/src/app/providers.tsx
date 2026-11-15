"use client";

import dynamic from "next/dynamic";
import { NuqsAdapter } from "nuqs/adapters/next/app";
import type { ReactNode } from "react";

import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SessionRuntime } from "@/features/auth/components/session-runtime";
import { ReauthenticationHost } from "@/features/reauthentication/components/reauthentication-host";
import { QueryProvider } from "@/lib/query/query-provider";

const ReactQueryDevtools =
  process.env.NODE_ENV === "development"
    ? dynamic(
        () => import("@tanstack/react-query-devtools").then((module) => module.ReactQueryDevtools),
        { ssr: false },
      )
    : null;

export function Providers({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <QueryProvider>
      <SessionRuntime />
      <TooltipProvider>
        <NuqsAdapter>
          {children}
          <ReauthenticationHost />
          <Toaster />
        </NuqsAdapter>
      </TooltipProvider>
      {ReactQueryDevtools ? <ReactQueryDevtools buttonPosition="bottom-left" /> : null}
    </QueryProvider>
  );
}
