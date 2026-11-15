import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";
import { platformList } from "@/features/publishing/platforms";

interface ChannelMarqueeProps {
  title: string;
  serifAccent?: boolean;
}

export function ChannelMarquee({ title, serifAccent = false }: ChannelMarqueeProps) {
  const names = platformList.map((platform) => platform.name);
  return (
    <section aria-labelledby="channels-title" className="py-20 sm:py-28">
      <h2
        id="channels-title"
        className="mx-auto w-full max-w-7xl px-4 text-sm font-medium text-subtle-foreground sm:px-6"
      >
        {title}
      </h2>
      <div className="relative mt-8 overflow-hidden [mask-image:linear-gradient(to_right,transparent,black_10%,black_90%,transparent)]">
        <ul className="sr-only">
          {names.map((name) => (
            <li key={name}>{name}</li>
          ))}
        </ul>
        <div aria-hidden="true" className="marquee-track flex w-max items-center">
          {[...names, ...names].map((name, index) => (
            <span
              key={`${name}-${String(index)}`}
              className="flex items-center text-[clamp(2.5rem,6vw,5rem)] leading-none font-medium tracking-[-0.045em] whitespace-nowrap text-foreground/40 transition-colors duration-300 hover:text-foreground"
            >
              <span
                className={
                  serifAccent && index % 2 === 1 ? "font-display font-normal italic" : undefined
                }
              >
                {name}
              </span>
              <BrandMarkIcon className="mx-8 size-5 sm:mx-12 sm:size-7" />
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}
