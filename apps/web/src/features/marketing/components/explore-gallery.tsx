import { galleryVideos } from "@/config/gallery";
import { GalleryTile } from "@/features/marketing/components/gallery-tile";

const FIRST_ROW_SIZE = 5;

const firstRowLayout = [
  "hidden lg:block [mask-image:linear-gradient(to_right,transparent,black_70%)]",
  "col-span-2 sm:col-span-1",
  "",
  "",
  "hidden lg:block [mask-image:linear-gradient(to_left,transparent,black_70%)]",
] as const;

const secondRowLayout = [
  { media: "aspect-[5/4]", drift: "[--drift-from:2rem] [--drift-to:-1rem]" },
  { media: "aspect-[3/4]", drift: "[--drift-from:5rem] [--drift-to:-2rem]" },
  { media: "aspect-square", drift: "[--drift-from:1rem] [--drift-to:-1rem]" },
  { media: "aspect-[3/4]", drift: "[--drift-from:4rem] [--drift-to:-2rem]" },
] as const;

export function ExploreGallery() {
  const firstRow = galleryVideos.slice(0, FIRST_ROW_SIZE);
  const secondRow = galleryVideos.slice(FIRST_ROW_SIZE);
  return (
    <section aria-labelledby="gallery-title" className="relative">
      <h2 id="gallery-title" className="sr-only">
        Gallery
      </h2>
      <div className="bg-crosshatch border-y border-foreground/15">
        <ul
          aria-label="Featured explainers"
          className="mx-auto grid w-full max-w-[100rem] grid-cols-2 gap-3 p-3 sm:grid-cols-3 lg:grid-cols-[0.6fr_1fr_1fr_1fr_0.6fr]"
        >
          {firstRow.map((video, index) => (
            <li key={video.id} className={firstRowLayout[index] ?? ""}>
              <GalleryTile
                video={video}
                index={index}
                showCaption={false}
                mediaClassName="h-48 sm:h-56 lg:h-64"
              />
            </li>
          ))}
        </ul>
        <ul
          aria-label="More explainers"
          className="mx-auto grid w-full max-w-7xl grid-cols-2 items-start gap-3 overflow-hidden px-3 pb-3 lg:grid-cols-4"
        >
          {secondRow.map((video, index) => {
            const layout = secondRowLayout[index] ?? secondRowLayout[0];
            return (
              <li key={video.id} className={`scroll-drift ${layout.drift}`}>
                <GalleryTile
                  video={video}
                  index={FIRST_ROW_SIZE + index}
                  mediaClassName={layout.media}
                />
              </li>
            );
          })}
        </ul>
      </div>
      <p className="mx-auto mt-4 max-w-7xl px-4 text-center text-xs text-muted-foreground sm:px-6">
        Sample motion previews. Hover or focus a tile to play it; on touch screens they play as they
        scroll into view.
      </p>
    </section>
  );
}
