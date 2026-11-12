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
      className="group/header fixed inset-x-0 top-0 z-40 flex justify-center px-3 transition-[padding] duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] data-[scrolled=true]:pt-3 motion-reduce:transition-none"
    >
      <div className="flex h-16 w-full max-w-7xl items-center justify-between gap-6 rounded-[1.75rem] border border-transparent px-4 transition-[max-width,height,background-color,border-color,box-shadow,padding] duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] group-data-[scrolled=true]/header:h-14 group-data-[scrolled=true]/header:max-w-[min(100%,48rem)] group-data-[scrolled=true]/header:border-foreground/15 group-data-[scrolled=true]/header:bg-ink/40 group-data-[scrolled=true]/header:pr-2 group-data-[scrolled=true]/header:pl-5 group-data-[scrolled=true]/header:shadow-2xl group-data-[scrolled=true]/header:shadow-ink/60 group-data-[scrolled=true]/header:backdrop-blur-2xl group-data-[scrolled=true]/header:backdrop-saturate-150 sm:px-6 motion-reduce:transition-none">
        {children}
      </div>
    </header>
  );
}
