"use client";

import { type ReactNode, useEffect, useState } from "react";

const SCROLLED_OFFSET = 24;

interface PublicHeaderShellProps {
  children: ReactNode;
}

export function PublicHeaderShell({ children }: PublicHeaderShellProps) {
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      setScrolled(window.scrollY > SCROLLED_OFFSET);
    };
    const onScroll = () => {
      if (frame === 0) {
        frame = window.requestAnimationFrame(update);
      }
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      if (frame !== 0) {
        window.cancelAnimationFrame(frame);
      }
    };
  }, []);

  return (
    <header
      data-scrolled={scrolled}
      className="group/header fixed inset-x-0 top-0 z-40 flex justify-center border-b border-transparent px-3 transition-[background-color,border-color] duration-300 data-[scrolled=true]:border-foreground/10 data-[scrolled=true]:bg-ink/80 data-[scrolled=true]:backdrop-blur-xl data-[scrolled=true]:backdrop-saturate-150 motion-reduce:transition-none"
    >
      <div className="flex h-16 w-full max-w-7xl items-center justify-between gap-6 px-4 sm:px-6">
        {children}
      </div>
    </header>
  );
}
