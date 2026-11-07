import { countLabel, type CreditLink, type MediaCredits } from "@/features/library/media-credits";

const linkClass =
  "rounded-sm underline underline-offset-4 hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

function CreditAnchor({ link }: { link: CreditLink }) {
  if (link.href === null) {
    return <span>{link.text}</span>;
  }
  return (
    <a href={link.href} target="_blank" rel="noopener noreferrer" className={linkClass}>
      {link.text}
    </a>
  );
}

export function MediaCreditList({ credits }: { credits: MediaCredits }) {
  const made = [
    credits.generatedImages > 0
      ? `${countLabel(credits.generatedImages, "image", "images")} generated with AI`
      : null,
    credits.generatedClips > 0
      ? `${countLabel(credits.generatedClips, "video clip", "video clips")} generated with AI`
      : null,
    credits.uploads > 0 ? `${countLabel(credits.uploads, "image", "images")} you uploaded` : null,
  ].filter((line) => line !== null);
  return (
    <div className="space-y-3 text-sm">
      {credits.stock.length === 0 ? null : (
        <ul aria-label="Stock media credits" className="space-y-2">
          {credits.stock.map((credit) => (
            <li key={credit.key} className="space-y-0.5">
              <p className="text-subtle-foreground">{credit.attribution}</p>
              <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
                {credit.author === null ? null : (
                  <span>
                    {"By "}
                    <CreditAnchor link={credit.author} />
                  </span>
                )}
                {credit.page === null ? null : <CreditAnchor link={credit.page} />}
                {credit.license === null ? null : (
                  <span>
                    {"License: "}
                    <CreditAnchor link={credit.license} />
                  </span>
                )}
              </p>
            </li>
          ))}
        </ul>
      )}
      {made.length === 0 ? null : (
        <ul aria-label="Other scene media" className="space-y-1 text-subtle-foreground">
          {made.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      {credits.providerLinks.length === 0 ? null : (
        <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {credits.providerLinks.map((link) => (
            <a
              key={link.provider}
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              className={linkClass}
            >
              {link.text}
            </a>
          ))}
        </p>
      )}
    </div>
  );
}
