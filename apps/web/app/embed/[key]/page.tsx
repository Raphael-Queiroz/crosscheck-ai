import { Suspense } from "react";
import { connection } from "next/server";

import { EmbedChat } from "@/components/embed-chat";
import { parseEmbedConfig } from "@/lib/embed-config";

async function EmbedPanel({ params }: { params: Promise<{ key: string }> }) {
  // Wait for a request so TURNSTILE_SITE_KEY and QUESTION_MAX_CHARS are read at runtime.
  await connection();
  const { key } = await params;
  const { turnstileSiteKey, questionMaxChars } = parseEmbedConfig();

  return (
    <EmbedChat
      assistantKey={key}
      turnstileSiteKey={turnstileSiteKey}
      questionMaxChars={questionMaxChars}
    />
  );
}

export default function EmbedPage({ params }: PageProps<"/embed/[key]">) {
  return (
    <Suspense fallback={null}>
      <EmbedPanel params={params} />
    </Suspense>
  );
}
