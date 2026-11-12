export interface GalleryVideo {
  id: string;
  title: string;
  subject: string;
  topic: string;
  video: string;
  poster: string;
}

const sample = (id: string, title: string, subject: string, topic: string): GalleryVideo => ({
  id,
  title,
  subject,
  topic,
  video: `/videos/gallery/${id}.mp4`,
  poster: `/images/gallery/${id}.webp`,
});

export const galleryVideos = [
  sample(
    "wave-interference",
    "How waves interfere",
    "Physics",
    "How two waves add up and cancel out",
  ),
  sample("fractals", "Why fractals repeat forever", "Mathematics", "Why fractals repeat forever"),
  sample("light-and-colour", "How light becomes colour", "Physics", "How light becomes colour"),
  sample(
    "cellular-automata",
    "The Game of Life",
    "Computer science",
    "How Conway's Game of Life works",
  ),
  sample("signals", "How a signal is sampled", "Engineering", "How a signal is sampled"),
  sample(
    "recursion",
    "Recursion in one picture",
    "Programming",
    "How recursion works, with the Sierpinski carpet",
  ),
  sample("sound-waves", "What a sound wave looks like", "Physics", "What a sound wave looks like"),
  sample("spiral-galaxies", "Why galaxies spiral", "Astronomy", "Why galaxies form spiral arms"),
  sample(
    "rule-110",
    "Simple rules, complex worlds",
    "Computer science",
    "How Rule 110 builds complexity from simple rules",
  ),
] as const satisfies readonly GalleryVideo[];

export const studioPreview = sample(
  "studio-preview",
  "Motionile studio preview",
  "Product",
  "A Motionile explainer",
);

export const createTopicHref = (topic: string): string =>
  `/create?topic=${encodeURIComponent(topic)}`;
