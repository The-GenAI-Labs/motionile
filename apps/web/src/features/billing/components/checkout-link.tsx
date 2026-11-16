"use client";

import type { Route } from "next";
import Link from "next/link";
import { type ReactNode, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { readSessionHint } from "@/lib/auth/cookies";

const subscribeToNothing = () => () => undefined;

const hasSessionHint = (): boolean => readSessionHint() !== null;

const serverHasSessionHint = (): boolean => false;

interface CheckoutLinkProps {
  path: string;
  children: ReactNode;
  variant?: "default" | "outline" | "brand" | "glass";
  size?: "default" | "pill";
}

export function CheckoutLink({ path, children, variant = "default", size }: CheckoutLinkProps) {
  const signedIn = useSyncExternalStore(subscribeToNothing, hasSessionHint, serverHasSessionHint);
  const href = signedIn ? path : `/login?next=${encodeURIComponent(path)}`;
  return (
    <Button asChild variant={variant} size={size} className="w-full">
      <Link href={href as Route} prefetch={false}>
        {children}
      </Link>
    </Button>
  );
}
