import Link from "next/link";
import { Suspense } from "react";

import { SiteShell } from "@/components/site-shell";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { resolveSiteLang, SITE_STRINGS, type SiteLang, withLang } from "@/lib/site-strings";

function HomeContent({ lang }: { lang: SiteLang }) {
  const strings = SITE_STRINGS[lang];

  return (
    <SiteShell lang={lang}>
      <section className="max-w-2xl">
        <h1 className="font-heading text-3xl font-semibold tracking-tight text-foreground sm:text-4xl">
          {strings["home.title"]}
        </h1>
        <p className="mt-4 text-base leading-relaxed text-muted-foreground sm:text-lg">
          {strings["home.subtitle"]}
        </p>
        <div className="mt-6">
          <Button asChild size="lg">
            <Link href={withLang("/try", lang)}>{strings["home.try"]}</Link>
          </Button>
        </div>
      </section>

      <section id="demos" className="mt-12 grid scroll-mt-8 grid-cols-1 gap-6 md:grid-cols-2">
        <Card className="justify-between">
          <CardHeader className="gap-2">
            <CardTitle>
              <h2>{strings["home.card.clinic.title"]}</h2>
            </CardTitle>
            <CardDescription className="leading-relaxed">
              {strings["home.card.clinic.body"]}
            </CardDescription>
          </CardHeader>
          <CardFooter>
            <Button asChild variant="outline">
              <Link href="/demo/clinic">{strings["home.card.open"]}</Link>
            </Button>
          </CardFooter>
        </Card>

        <Card className="justify-between">
          <CardHeader className="gap-2">
            <CardTitle>
              <h2>{strings["home.card.aviation.title"]}</h2>
            </CardTitle>
            <CardDescription className="leading-relaxed">
              {strings["home.card.aviation.body"]}
            </CardDescription>
          </CardHeader>
          <CardFooter>
            <Button asChild variant="outline">
              <Link href="/demo/aviation">{strings["home.card.open"]}</Link>
            </Button>
          </CardFooter>
        </Card>
      </section>
    </SiteShell>
  );
}

async function HomeResolved({
  searchParams,
}: Pick<PageProps<"/">, "searchParams">) {
  const params = await searchParams;
  const lang = resolveSiteLang(params.lang);
  return <HomeContent lang={lang} />;
}

export default function HomePage({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={null}>
      <HomeResolved searchParams={searchParams} />
    </Suspense>
  );
}
