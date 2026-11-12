import Link from "next/link";

import { SiteLogo } from "@/components/layouts/site-logo";
import { footerNavigation } from "@/config/navigation";
import { siteConfig } from "@/config/site";

const linkClassName =
  "rounded-sm text-sm text-muted-foreground transition-colors hover:text-brand focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

const contactLinks = [
  { title: "Support", email: siteConfig.contact.supportEmail },
  { title: "Billing", email: siteConfig.contact.billingEmail },
  { title: "Privacy", email: siteConfig.contact.privacyEmail },
  { title: "Grievances", email: siteConfig.contact.grievanceEmail },
] as const;

const socialLinks = [
  { title: "YouTube", href: siteConfig.social.youtube },
  { title: "LinkedIn", href: siteConfig.social.linkedin },
  { title: "X", href: siteConfig.social.x },
] as const;

export function PublicFooter() {
  return (
    <footer className="relative overflow-hidden border-t border-foreground/10 bg-ink">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-40 left-1/2 h-80 w-[48rem] -translate-x-1/2 rounded-full bg-brand/10 blur-3xl"
      />
      <div className="relative mx-auto grid w-full max-w-7xl gap-12 px-4 py-16 sm:px-6 md:grid-cols-[1.6fr_repeat(3,1fr)]">
        <div className="flex flex-col gap-4">
          <SiteLogo />
          <p className="max-w-xs text-sm text-muted-foreground">{siteConfig.tagline}</p>
          <ul aria-label="Follow Motionile" className="flex gap-4">
            {socialLinks.map((link) => (
              <li key={link.title}>
                <a
                  href={link.href}
                  rel="noopener noreferrer"
                  target="_blank"
                  className={linkClassName}
                >
                  {link.title}
                  <span className="sr-only"> (opens in a new tab)</span>
                </a>
              </li>
            ))}
          </ul>
        </div>
        {footerNavigation.map((group) => (
          <nav key={group.title} aria-label={group.title}>
            <h2 className="font-mono text-xs tracking-[0.2em] text-subtle-foreground uppercase">
              {group.title}
            </h2>
            <ul className="mt-4 flex flex-col gap-2.5">
              {group.links.map((link) => (
                <li key={link.href}>
                  <Link href={link.href} className={linkClassName}>
                    {link.title}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        ))}
        <section aria-labelledby="footer-contact-title">
          <h2
            id="footer-contact-title"
            className="font-mono text-xs tracking-[0.2em] text-subtle-foreground uppercase"
          >
            Contact
          </h2>
          <dl className="mt-4 flex flex-col gap-2.5">
            {contactLinks.map((contact) => (
              <div key={contact.title} className="flex flex-col">
                <dt className="text-xs text-muted-foreground">{contact.title}</dt>
                <dd>
                  <a href={`mailto:${contact.email}`} className={linkClassName}>
                    {contact.email}
                  </a>
                </dd>
              </div>
            ))}
          </dl>
        </section>
      </div>
      <p
        aria-hidden="true"
        className="relative mx-auto -mb-6 w-full max-w-7xl bg-gradient-to-b from-foreground/15 to-transparent bg-clip-text px-4 text-center text-[clamp(4rem,17vw,15rem)] leading-none font-semibold tracking-tighter text-transparent select-none sm:px-6"
      >
        {siteConfig.name}
      </p>
      <div className="relative border-t border-foreground/10">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-2 px-4 py-6 text-xs text-muted-foreground sm:flex-row sm:justify-between sm:px-6">
          <p>
            © {new Date().getFullYear()} {siteConfig.name}. Made in India.
          </p>
          <address className="not-italic">
            {siteConfig.legal.entityName}, {siteConfig.legal.registeredAddress}
          </address>
        </div>
      </div>
    </footer>
  );
}
