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
