"use client";

import Image from "next/image";
import { useEffect, useRef } from "react";

import { HoverVideo } from "@/features/marketing/components/hover-video";

interface OrbitImage {
  id: string;
  kind: "image";
  src: string;
  width: number;
  height: number;
}

interface OrbitVideo {
  id: string;
  kind: "video";
  src: string;
  poster: string;
}

type OrbitItem = OrbitImage | OrbitVideo;

const orbitImage = (id: string, width: number, height: number): OrbitImage => ({
  id,
  kind: "image",
  src: `/images/hero/orbit/${id}.webp`,
  width,
  height,
});

const orbitVideo = (id: string): OrbitVideo => ({
  id,
  kind: "video",
  src: `/videos/gallery/${id}.mp4`,
  poster: `/images/gallery/${id}.webp`,
});

const orbitItems: readonly OrbitItem[] = [
  orbitImage("sunset-ridge", 297, 189),
  orbitVideo("wave-interference"),
  orbitImage("camera-lens", 237, 213),
  orbitImage("football-ball", 520, 281),
  orbitVideo("spiral-galaxies"),
  orbitImage("astronaut", 309, 201),
  orbitImage("stadium-lights", 520, 295),
  orbitVideo("sound-waves"),
  orbitImage("beach-jump", 258, 231),
  orbitImage("football-boot", 513, 380),
  orbitVideo("recursion"),
  {
    id: "fractals",
    kind: "image",
    src: "/images/gallery/fractals.webp",
    width: 480,
    height: 480,
  },
];

const REVOLUTION_MS = 140_000;
const FULL_TURN = Math.PI * 2;
const POINTER_EASING = 0.05;

const clamp = (value: number, low: number, high: number): number =>
  Math.min(high, Math.max(low, value));

function OrbitMedia({ item }: { item: OrbitItem }) {
  if (item.kind === "video") {
    return (
      <HoverVideo
        src={item.src}
        poster={item.poster}
        playInView
        className="size-full"
        videoClassName="size-full object-cover"
      />
    );
  }
  return (
    <Image
      src={item.src}
      alt=""
      width={item.width}
      height={item.height}
      sizes="(min-width: 64rem) 9rem, 6rem"
      className="size-full object-cover"
    />
  );
}

export function HeroOrbit() {
  const rootRef = useRef<HTMLDivElement>(null);
  const cardRefs = useRef<(HTMLLIElement | null)[]>([]);
  const pausedRef = useRef(false);

  useEffect(() => {
    const root = rootRef.current;
    if (root === null) {
      return;
    }
    const section = root.closest("section");
    const reducedMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const followsPointer =
      !reducedMotion &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(hover: hover)").matches;

    let width = root.clientWidth;
    let height = root.clientHeight;
    let phase = -0.18;
    let last = performance.now();
    let frame = 0;
    let running = false;
    let pointerX = 0;
    let pointerY = 0;
    let targetX = 0;
    let targetY = 0;

    const place = () => {
      const narrow = width < 640;
      const radiusX = narrow ? width * 0.62 : Math.min(width * 0.46, 640);
      const radiusY = height * (narrow ? 0.42 : 0.4);
      const cards = cardRefs.current;
      cards.forEach((card, index) => {
        if (card === null) {
          return;
        }
        const angle = phase + (index / cards.length) * FULL_TURN;
        const sine = Math.sin(angle);
        const cosine = Math.cos(angle);
        const x = radiusX * sine + pointerX * 16;
        const y = -radiusY * cosine + pointerY * 10;
        const opacity = clamp((0.55 + cosine) / 0.5, 0, 1);
        const scale = 0.88 + 0.16 * Math.max(cosine, 0);
        card.style.transform = `translate(-50%, -50%) translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) rotateX(12deg) rotateY(${(-24 * sine).toFixed(2)}deg) rotateZ(${(9 * sine).toFixed(2)}deg) scale(${scale.toFixed(3)})`;
        card.style.opacity = opacity.toFixed(3);
        card.style.visibility = opacity === 0 ? "hidden" : "visible";
      });
      section?.style.setProperty("--hero-px", pointerX.toFixed(3));
      section?.style.setProperty("--hero-py", pointerY.toFixed(3));
    };

    const tick = (now: number) => {
      const elapsed = Math.min(now - last, 64);
      last = now;
      if (!pausedRef.current && !reducedMotion) {
        phase += (elapsed / REVOLUTION_MS) * FULL_TURN;
      }
      pointerX += (targetX - pointerX) * POINTER_EASING;
      pointerY += (targetY - pointerY) * POINTER_EASING;
      place();
      frame = requestAnimationFrame(tick);
    };

    const start = () => {
      if (running || reducedMotion) {
        return;
      }
      running = true;
      last = performance.now();
      frame = requestAnimationFrame(tick);
    };

    const stop = () => {
      running = false;
      cancelAnimationFrame(frame);
    };

    const resize =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            width = root.clientWidth;
            height = root.clientHeight;
            place();
          });
    resize?.observe(root);

    const visibility =
      typeof IntersectionObserver === "undefined"
        ? null
        : new IntersectionObserver(([entry]) => {
            if (entry?.isIntersecting === true) {
              start();
            } else {
              stop();
            }
          });
    visibility?.observe(root);

    const followPointer = (event: PointerEvent) => {
      targetX = (event.clientX / window.innerWidth) * 2 - 1;
      targetY = (event.clientY / window.innerHeight) * 2 - 1;
    };
    if (followsPointer) {
      window.addEventListener("pointermove", followPointer, { passive: true });
    }

    place();
    if (visibility === null) {
      start();
    }

    return () => {
      stop();
      resize?.disconnect();
      visibility?.disconnect();
      window.removeEventListener("pointermove", followPointer);
    };
  }, []);

  return (
    <div
      ref={rootRef}
      aria-hidden="true"
      className="hero-orbit absolute inset-0 [perspective:1400px]"
    >
      <ul>
        {orbitItems.map((item, index) => (
          <li
            key={item.id}
            ref={(card) => {
              cardRefs.current[index] = card;
            }}
            onPointerEnter={() => {
              pausedRef.current = true;
            }}
            onPointerLeave={() => {
              pausedRef.current = false;
            }}
            className="group absolute top-1/2 left-1/2 z-0 h-[4.25rem] w-24 opacity-0 hover:z-30 sm:h-[5.5rem] sm:w-32 lg:h-28 lg:w-40"
          >
            <div className="size-full overflow-hidden rounded-2xl bg-surface shadow-[0_1.5rem_3rem_-1rem] ring-1 shadow-foreground/35 ring-foreground/5 transition-[scale,box-shadow] duration-500 ease-out group-hover:scale-[1.35] group-hover:shadow-[0_2rem_4rem_-1rem]">
              <OrbitMedia item={item} />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
