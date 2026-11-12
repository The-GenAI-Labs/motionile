import { platformList } from "@/features/publishing/platforms";

interface ChannelMarqueeProps {
  title: string;
}

export function ChannelMarquee({ title }: ChannelMarqueeProps) {
  const names = platformList.map((platform) => platform.name);
  return (
    <section aria-labelledby="channels-title" className="border-y border-foreground/10 py-10">
      <h2
        id="channels-title"
        className="px-4 text-center font-mono text-xs tracking-[0.25em] text-muted-foreground uppercase"
      >
        {title}
      </h2>
      <div className="relative mt-8 overflow-hidden [mask-image:linear-gradient(to_right,transparent,black_12%,black_88%,transparent)]">
        <ul className="sr-only">
          {names.map((name) => (
            <li key={name}>{name}</li>
          ))}
        </ul>
        <div aria-hidden="true" className="marquee-track flex w-max gap-14 pr-14">
          {[...names, ...names].map((name, index) => (
            <span
              key={`${name}-${String(index)}`}
              className="text-2xl font-semibold tracking-tight whitespace-nowrap text-foreground/35 transition-colors hover:text-brand"
            >
              {name}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}
