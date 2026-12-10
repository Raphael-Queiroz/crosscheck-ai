export type WidgetLocale = "en" | "pt";

export type AssistantConfig = {
  name: string;
  locale: string;
  suggested_questions: string[];
  notices: string[];
};

export type MessageOutcome =
  | "answered"
  | "partially_verified"
  | "refused_no_evidence"
  | "refused_unverified"
  | "limit_reached"
  | "error";

export type MessageStatement = {
  text: string;
  sources: number[];
};

export type MessageSource = {
  n: number;
  document_id: string;
  title: string;
  page: number;
  quote: string;
  revision: string | null;
  url: string;
};

export type RelatedSource = {
  title: string;
  page: number;
  url: string;
};

export type MessageUsage = {
  latency_ms: number;
  tokens_in: number | null;
  tokens_out: number | null;
  cost_usd: number;
  provider_slot: string | null;
};

export type MessageResponse = {
  conversation_id: string;
  outcome: MessageOutcome;
  language: string;
  statements: MessageStatement[];
  sources: MessageSource[];
  related: RelatedSource[];
  usage: MessageUsage;
};

export type WidgetStrings = {
  title: string;
  intro: string;
  suggestions: string;
  placeholder: string;
  counter: string;
  send: string;
  close: string;
  you: string;
  working: string;
  stepSearch: string;
  stepCheck: string;
  sources: string;
  partial: string;
  refused: string;
  related: string;
  limit: string;
  limitHome: string;
  limitPaused: string;
  error: string;
  retry: string;
  usage: string;
  usageFree: string;
  sourcePage: string;
  sourceRevision: string;
  sourceOpen: string;
  sourceMore: string;
};

// Binding copy from docs/spec/ui-brief.md section 7.
export const WIDGET_STRINGS: Record<WidgetLocale, WidgetStrings> = {
  en: {
    title: "{name} assistant",
    intro: "Answers only from this company's documents, with the page as proof.",
    suggestions: "Try asking:",
    placeholder: "Type your question…",
    counter: "{n} / {max}",
    send: "Send",
    close: "Close",
    you: "You",
    working: "Working on it…",
    stepSearch: "Searching the documents",
    stepCheck: "Checking the sources",
    sources: "Sources",
    partial: "Part of the answer could not be checked against the documents and was removed.",
    refused: "I couldn't find this in {name}'s documents, so I won't answer it.",
    related: "Possibly related (not an answer):",
    limit: "The demo has reached its limit for now. Come back later.",
    limitHome: "Go to the home page",
    limitPaused: "Questions are paused",
    error: "Something went wrong. Your question was not answered.",
    retry: "Try again",
    usage: "{seconds} s · {tokens} tokens · ${cost}",
    usageFree: "{seconds} s · {tokens} tokens · free",
    sourcePage: "page {page}",
    sourceRevision: "Revision {revision}",
    sourceOpen: "Open PDF",
    sourceMore: "Show more",
  },
  pt: {
    title: "Assistente {name}",
    intro: "Responde só com base nos documentos desta empresa, com a página como prova.",
    suggestions: "Experimente perguntar:",
    placeholder: "Digite sua pergunta…",
    counter: "{n} / {max}",
    send: "Enviar",
    close: "Fechar",
    you: "Você",
    working: "Trabalhando nisso…",
    stepSearch: "Procurando nos documentos",
    stepCheck: "Conferindo as fontes",
    sources: "Fontes",
    partial: "Parte da resposta não pôde ser conferida nos documentos e foi removida.",
    refused: "Não encontrei isso nos documentos de {name}, então não vou responder.",
    related: "Talvez relacionado (não é uma resposta):",
    limit: "A demonstração atingiu o limite por enquanto. Volte mais tarde.",
    limitHome: "Ir para a página inicial",
    limitPaused: "Perguntas pausadas",
    error: "Algo deu errado. Sua pergunta não foi respondida.",
    retry: "Tentar de novo",
    usage: "{seconds} s · {tokens} tokens · US$ {cost}",
    usageFree: "{seconds} s · {tokens} tokens · gratuito",
    sourcePage: "página {page}",
    sourceRevision: "Revisão {revision}",
    sourceOpen: "Abrir PDF",
    sourceMore: "Mostrar mais",
  },
};

export function resolveWidgetLocale(locale?: string | null): WidgetLocale {
  return locale === "pt" ? "pt" : "en";
}

export function formatTemplate(
  template: string,
  values: Record<string, string | number>,
): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in values ? String(values[key]) : match,
  );
}

// Match Python's len(question) by counting Unicode code points, not UTF-16 code units.
export function countChars(value: string): number {
  return Array.from(value).length;
}

export function formatUsage(usage: MessageUsage, locale: WidgetLocale): string {
  const numberLocale = locale === "pt" ? "pt-BR" : "en-US";
  const seconds = new Intl.NumberFormat(numberLocale, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(usage.latency_ms / 1000);

  const hasTokens = usage.tokens_in !== null || usage.tokens_out !== null;
  const tokensText = hasTokens
    ? new Intl.NumberFormat(numberLocale, {
        maximumFractionDigits: 0,
      }).format((usage.tokens_in ?? 0) + (usage.tokens_out ?? 0))
    : null;

  const isFree = usage.cost_usd === 0;
  const costText = isFree
    ? null
    : new Intl.NumberFormat(numberLocale, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 6,
      }).format(usage.cost_usd);

  if (tokensText !== null) {
    const strings = WIDGET_STRINGS[locale];
    return isFree
      ? formatTemplate(strings.usageFree, { seconds, tokens: tokensText })
      : formatTemplate(strings.usage, { seconds, tokens: tokensText, cost: costText! });
  }

  const costPart = isFree
    ? locale === "pt"
      ? "gratuito"
      : "free"
    : locale === "pt"
      ? `US$ ${costText}`
      : `$${costText}`;
  return `${seconds} s · ${costPart}`;
}

// Allow only relative app paths or http(s) URLs from the API payload.
export function safeHref(url: string): string | undefined {
  if ((url.startsWith("/") && !url.startsWith("//")) || /^https?:\/\//i.test(url)) {
    return url;
  }
  return undefined;
}
