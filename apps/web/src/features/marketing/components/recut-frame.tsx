import { galleryVideos } from "@/config/gallery";
import { HoverVideo } from "@/features/marketing/components/hover-video";

const cuts = [
  { aspect: "16:9", use: "YouTube", delay: "[--recut-delay:0s]" },
  { aspect: "9:16", use: "Shorts and Reels", delay: "[--recut-delay:-6s]" },
  { aspect: "1:1", use: "Feeds", delay: "[--recut-delay:-3s]" },
] as const;

const cropMarks = [
  "top-0 left-0 border-t border-l",
  "top-0 right-0 border-t border-r",
  "bottom-0 left-0 border-b border-l",
  "right-0 bottom-0 border-r border-b",
] as const;

export function RecutFrame() {
  const sample = galleryVideos[7];
  return (
    <div aria-hidden="true" className="flex w-full max-w-md flex-col gap-5">
      <div className="relative aspect-square">
        {cropMarks.map((mark) => (
          <span key={mark} className={`absolute size-5 border-foreground/70 ${mark}`} />
        ))}
        <HoverVideo
          src={sample.video}
          poster={sample.poster}
          playInView
          className="recut-clip absolute inset-3 bg-ink"
          videoClassName="size-full object-cover"
        />
      </div>
      <ul className="grid grid-cols-3 gap-px overflow-hidden rounded-lg border border-foreground/20 bg-foreground/20 text-xs">
        {cuts.map((cut) => (
          <li
            key={cut.aspect}
            className={`recut-label flex flex-col gap-1 bg-cobalt-deep/70 px-3 py-2.5 backdrop-blur ${cut.delay}`}
          >
            <span className="font-mono text-sm">{cut.aspect}</span>
            <span className="text-foreground/75">{cut.use}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
