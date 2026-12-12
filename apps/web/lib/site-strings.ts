export type SiteLang = "en" | "pt";

export const SITE_BRAND = "Crosscheck";
export const SOURCE_REPO_URL = "https://github.com/Raphael-Queiroz/crosscheck-ai";
// Provisional until the case study exists (T-063, D-036 point 2).
export const CASE_STUDY_URL = `${SOURCE_REPO_URL}#readme`;

export type SiteStrings = {
  "nav.demos": string;
  "nav.try": string;
  "nav.install": string;
  "nav.quality": string;
  "nav.lang.en": string;
  "nav.lang.pt": string;
  "footer.source": string;
  "footer.case_study": string;
  "home.title": string;
  "home.subtitle": string;
  "home.card.clinic.title": string;
  "home.card.clinic.body": string;
  "home.card.aviation.title": string;
  "home.card.aviation.body": string;
  "home.card.open": string;
  "home.try": string;
  "notice.clinic": string;
  "notice.aviation": string;
  "try.title": string;
  "try.notice": string;
  "try.accept": string;
  "try.start": string;
  "try.drop": string;
  "try.limits": string;
  "try.pages": string;
  "try.pages.value": string;
  "try.files": string;
  "try.expires": string;
  "try.status.waiting": string;
  "try.status.reading": string;
  "try.status.ready": string;
  "try.status.rejected": string;
  "try.reason.size": string;
  "try.reason.type": string;
  "try.reason.pages": string;
  "try.reason.page_budget": string;
  "try.reason.no_text": string;
  "try.reason.page_chars": string;
  "try.reason.text_budget": string;
  "try.reason.global": string;
  "try.reason.timeout": string;
  "try.chat.empty": string;
  "try.reason.files": string;
  "try.reason.busy": string;
  "try.reason.other": string;
  "try.error": string;
  "try.lost": string;
};

// Binding copy from docs/spec/ui-brief.md section 7.
export const SITE_STRINGS: Record<SiteLang, SiteStrings> = {
  en: {
    "nav.demos": "Demos",
    "nav.try": "Try",
    "nav.install": "Install",
    "nav.quality": "Quality",
    "nav.lang.en": "EN",
    "nav.lang.pt": "PT",
    "footer.source": "Source code",
    "footer.case_study": "Case study",
    "home.title": "Customer-service assistants you can check",
    "home.subtitle":
      "Every answer shows the document, the page and the original excerpt behind it. No source, no answer.",
    "home.card.clinic.title": "Clinic",
    "home.card.clinic.body":
      "A fictional clinic answering patients from its own guides, in Portuguese.",
    "home.card.aviation.title": "Aviation",
    "home.card.aviation.body":
      "A fictional aircraft maintenance shop answering from public FAA handbooks, in English.",
    "home.card.open": "Open the demo",
    "home.try": "Try with your PDF",
    "notice.clinic": "This clinic is fictional. Its documents were written for this demo.",
    "notice.aviation":
      "Ridgeline Aero Maintenance is fictional. This demo uses only public FAA material. Do not use it for operational decisions.",
    "try.title": "Try Crosscheck with your own PDF",
    "try.notice":
      "Don't upload confidential or personal data. Your files are processed by an AI provider that may use them. Everything is deleted after {hours} hours.",
    "try.accept": "I understand",
    "try.start": "Start the trial",
    "try.drop": "Drop PDFs here or choose files",
    "try.limits":
      "Up to {files} files, {mb} MB and {pages} pages each, {total} pages in total.",
    "try.pages": "Pages used",
    "try.pages.value": "{used} of {max}",
    "try.files": "Files",
    "try.expires": "Deleted in {hours} h",
    "try.status.waiting": "Waiting",
    "try.status.reading": "Reading…",
    "try.status.ready": "Ready · {pages} pages",
    "try.status.rejected": "Rejected: {reason}",
    "try.reason.size": "the file is larger than {mb} MB.",
    "try.reason.type": "it isn't a PDF.",
    "try.reason.pages": "it has more than {pages} pages.",
    "try.reason.page_budget": "it would go over your {total}-page budget.",
    "try.reason.no_text": "no readable text. Is it a scanned image?",
    "try.reason.page_chars": "a page has more than {chars} characters of text.",
    "try.reason.text_budget": "it would go over your text budget.",
    "try.reason.global": "the demo has reached today's upload limit. Try again tomorrow.",
    "try.reason.timeout": "it took too long to read.",
    "try.chat.empty": "Ask something your PDF answers.",
    "try.reason.files": "you already have {files} files.",
    "try.reason.busy": "another file is being read right now. Try again in a moment.",
    "try.reason.other": "it couldn't be processed. Try another file.",
    "try.error": "The trial couldn't be started. Try again.",
    "try.lost": "This trial can no longer be used from this page. Start a new one.",
  },
  pt: {
    "nav.demos": "Demonstrações",
    "nav.try": "Testar",
    "nav.install": "Instalar",
    "nav.quality": "Qualidade",
    "nav.lang.en": "EN",
    "nav.lang.pt": "PT",
    "footer.source": "Código-fonte",
    "footer.case_study": "Estudo de caso",
    "home.title": "Assistentes de atendimento que você pode conferir",
    "home.subtitle":
      "Cada resposta mostra o documento, a página e o trecho original que a sustentam. Sem fonte, sem resposta.",
    "home.card.clinic.title": "Clínica",
    "home.card.clinic.body":
      "Uma clínica fictícia que responde pacientes com base nos próprios guias, em português.",
    "home.card.aviation.title": "Aviação",
    "home.card.aviation.body":
      "Uma oficina de manutenção aeronáutica fictícia que responde com base em manuais públicos da FAA, em inglês.",
    "home.card.open": "Abrir a demonstração",
    "home.try": "Testar com o seu PDF",
    "notice.clinic": "Esta clínica é fictícia. Os documentos foram escritos para esta demonstração.",
    "notice.aviation":
      "A Ridgeline Aero Maintenance é fictícia. Esta demonstração usa apenas material público da FAA. Não a use para decisões operacionais.",
    "try.title": "Teste o Crosscheck com o seu PDF",
    "try.notice":
      "Não envie dados confidenciais ou pessoais. Seus arquivos são processados por um provedor de IA que pode usá-los. Tudo é apagado depois de {hours} horas.",
    "try.accept": "Entendi",
    "try.start": "Começar o teste",
    "try.drop": "Solte os PDFs aqui ou escolha os arquivos",
    "try.limits":
      "Até {files} arquivos, {mb} MB e {pages} páginas cada, {total} páginas no total.",
    "try.pages": "Páginas usadas",
    "try.pages.value": "{used} de {max}",
    "try.files": "Arquivos",
    "try.expires": "Apagado em {hours} h",
    "try.status.waiting": "Na fila",
    "try.status.reading": "Lendo…",
    "try.status.ready": "Pronto · {pages} páginas",
    "try.status.rejected": "Recusado: {reason}",
    "try.reason.size": "o arquivo tem mais de {mb} MB.",
    "try.reason.type": "não é um PDF.",
    "try.reason.pages": "tem mais de {pages} páginas.",
    "try.reason.page_budget": "ultrapassaria seu limite de {total} páginas.",
    "try.reason.no_text": "nenhum texto legível. É uma imagem escaneada?",
    "try.reason.page_chars": "uma página tem mais de {chars} caracteres de texto.",
    "try.reason.text_budget": "ultrapassaria seu limite de texto.",
    "try.reason.global": "a demonstração atingiu o limite de envios de hoje. Tente amanhã.",
    "try.reason.timeout": "demorou demais para ser lido.",
    "try.chat.empty": "Pergunte algo que o seu PDF responde.",
    "try.reason.files": "você já tem {files} arquivos.",
    "try.reason.busy": "outro arquivo está sendo lido agora. Tente de novo em instantes.",
    "try.reason.other": "não foi possível processá-lo. Tente outro arquivo.",
    "try.error": "Não foi possível começar o teste. Tente de novo.",
    "try.lost": "Este teste não pode mais ser usado nesta página. Comece um novo.",
  },
};

export function resolveSiteLang(value: string | string[] | undefined): SiteLang {
  return value === "pt" ? "pt" : "en";
}

export function withLang(href: string, lang: SiteLang): string {
  if (lang !== "pt") {
    return href;
  }
  const hashIndex = href.indexOf("#");
  if (hashIndex === -1) {
    return `${href}?lang=pt`;
  }
  return `${href.slice(0, hashIndex)}?lang=pt${href.slice(hashIndex)}`;
}
