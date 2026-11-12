"use client";

import { type ReactNode, useEffect, useRef } from "react";

const MOSTLY_VISIBLE_RATIO = 0.6;

interface HoverVideoProps {
  src: string;
  poster: string;
  className?: string;
  videoClassName?: string;
  playInView?: boolean;
  children?: ReactNode;
}

const prefers = (query: string): boolean =>
  typeof window.matchMedia === "function" && window.matchMedia(query).matches;

export function HoverVideo({
  src,
  poster,
  className,
  videoClassName,
  playInView = false,
  children,
}: HoverVideoProps) {
  const frameRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const frame = frameRef.current;
    const video = videoRef.current;
    if (frame === null || video === null || typeof IntersectionObserver === "undefined") {
      return;
    }
    const autoplayWhenVisible =
      !prefers("(prefers-reduced-motion: reduce)") && (playInView || prefers("(hover: none)"));
    let hovered = false;
    let inView = false;
    let mostlyVisible = false;

    const sync = () => {
      const shouldPlay = inView && (hovered || (autoplayWhenVisible && mostlyVisible));
      if (shouldPlay) {
        video.play().catch(() => undefined);
      } else {
        video.pause();
      }
    };

    const observer = new IntersectionObserver(
      ([entry]) => {
        const ratio = entry?.intersectionRatio ?? 0;
        inView = ratio > 0;
        mostlyVisible = ratio >= MOSTLY_VISIBLE_RATIO;
        sync();
      },
      { threshold: [0, MOSTLY_VISIBLE_RATIO] },
    );
    const start = () => {
      hovered = true;
      sync();
    };
    const stop = () => {
      hovered = false;
      sync();
    };

    observer.observe(frame);
    frame.addEventListener("pointerenter", start);
    frame.addEventListener("pointerleave", stop);
    frame.addEventListener("focusin", start);
    frame.addEventListener("focusout", stop);
    return () => {
      observer.disconnect();
      frame.removeEventListener("pointerenter", start);
      frame.removeEventListener("pointerleave", stop);
      frame.removeEventListener("focusin", start);
      frame.removeEventListener("focusout", stop);
      video.pause();
    };
  }, [playInView]);

  return (
    <div ref={frameRef} className={className}>
      <video
        ref={videoRef}
        muted
        loop
        playsInline
        preload="none"
        poster={poster}
        aria-hidden="true"
        tabIndex={-1}
        className={videoClassName}
      >
        <source src={src} type="video/mp4" />
      </video>
      {children}
    </div>
  );
}
