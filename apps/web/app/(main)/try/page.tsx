import { Suspense } from "react";
import { connection } from "next/server";

import { SiteShell } from "@/components/site-shell";
import { TryPage } from "@/components/try-page";
import { parseEmbedConfig } from "@/lib/embed-config";
import { resolveSiteLang } from "@/lib/site-strings";
import { parseTryConfig } from "@/lib/try-config";

async function TryContent({ searchParams }: Pick<PageProps<"/try">, "searchParams">) {
  // Wait for a request so TURNSTILE_SITE_KEY, QUESTION_MAX_CHARS and SBX_* are read at runtime.
  await connection();
  const params = await searchParams;
  const lang = resolveSiteLang(params.lang);
  const { turnstileSiteKey, questionMaxChars } = parseEmbedConfig();
  const limits = parseTryConfig();

  return (
    <SiteShell lang={lang}>
      <TryPage
        lang={lang}
        turnstileSiteKey={turnstileSiteKey}
        questionMaxChars={questionMaxChars}
        limits={limits}
      />
    </SiteShell>
  );
}

export default function TryRoutePage({ searchParams }: PageProps<"/try">) {
  return (
    <Suspense fallback={null}>
      <TryContent searchParams={searchParams} />
    </Suspense>
  );
}
