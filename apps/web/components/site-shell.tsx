import Link from "next/link";
import type { ReactNode } from "react";

import {
  CASE_STUDY_URL,
  SITE_BRAND,
  SITE_STRINGS,
  type SiteLang,
  SOURCE_REPO_URL,
  withLang,
} from "@/lib/site-strings";
import { cn } from "@/lib/utils";

type SiteShellProps = {
  lang: SiteLang;
  children: ReactNode;
};

const NAV_LINK_CLASS =
  "rounded-sm text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card";

const FOOTER_LINK_CLASS =
  "rounded-sm text-sm text-muted-foreground underline-offset-4 transition-colors hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background";

export function SiteShell({ lang, children }: SiteShellProps) {
  const strings = SITE_STRINGS[lang];
  const isPt = lang === "pt";

  const langLinkClass = (active: boolean) =>
    cn(
      "rounded px-2 py-1 font-mono text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      active
        ? "bg-primary font-medium text-primary-foreground"
        : "text-muted-foreground hover:text-foreground",
    );

  return (
    <div
      lang={isPt ? "pt-BR" : undefined}
      className="flex min-h-screen flex-col bg-background text-foreground"
    >
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex w-full max-w-[1200px] flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-4 sm:px-6">
          <Link
            href={withLang("/", lang)}
            className="rounded-sm font-heading text-base font-semibold tracking-tight text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card"
          >
            {SITE_BRAND}
          </Link>

          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <nav
              aria-label={isPt ? "Navegação principal" : "Primary"}
              className="flex flex-wrap items-center gap-x-4 gap-y-2"
            >
              <Link href={withLang("/#demos", lang)} className={NAV_LINK_CLASS}>
                {strings["nav.demos"]}
              </Link>
              <Link href={withLang("/try", lang)} className={NAV_LINK_CLASS}>
                {strings["nav.try"]}
              </Link>
              <Link href={withLang("/install", lang)} className={NAV_LINK_CLASS}>
                {strings["nav.install"]}
              </Link>
              <Link href={withLang("/quality", lang)} className={NAV_LINK_CLASS}>
                {strings["nav.quality"]}
              </Link>
            </nav>

            <div className="inline-flex items-center rounded-md border border-border bg-background p-0.5">
              <Link
                href="/"
                aria-current={lang === "en" ? "true" : undefined}
                className={langLinkClass(lang === "en")}
              >
                {strings["nav.lang.en"]}
              </Link>
              <Link
                href="/?lang=pt"
                aria-current={lang === "pt" ? "true" : undefined}
                className={langLinkClass(lang === "pt")}
              >
                {strings["nav.lang.pt"]}
              </Link>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1200px] flex-1 px-4 py-12 sm:px-6 sm:py-16">
        {children}
      </main>

      <footer className="border-t border-border">
        <div className="mx-auto flex w-full max-w-[1200px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-6 sm:px-6">
          <a href={SOURCE_REPO_URL} className={FOOTER_LINK_CLASS}>
            {strings["footer.source"]}
          </a>
          <a href={CASE_STUDY_URL} className={FOOTER_LINK_CLASS}>
            {strings["footer.case_study"]}
          </a>
        </div>
      </footer>
    </div>
  );
}
