# UI direction brief

What each screen shows and in which states. M3 interface tasks are built against this file once the owner has approved it (T-005).
Components come from shadcn/ui. Copy is in section 7; the wireframes use the English strings.

## 1. Pages

| Path | What it is for | Requirements |
|---|---|---|
| `/` | Home. Two cards (Clinic, Aviation) and a "Try with your PDF" button. Each opens in one click with no sign-up. EN/PT switch in the header. | R-UI-01 |
| `/demo/clinic` | The website of Clínica Serra Clara, a fictional clinic, that installs the widget with the real script tag. Notice that the clinic is fictional. Documents in Portuguese. | R-UI-02, R-UI-06 |
| `/demo/aviation` | The website of Ridgeline Aero Maintenance, a fictional aircraft maintenance shop, that installs the widget with the real script tag. Notice that the shop is fictional, that it uses only public FAA material and that it must not be used for operational decisions. Documents in English. | R-UI-02, R-UI-06 |
| `/try` | Free trial: notice, upload, per-file status, page budget, chat. | R-UI-03, R-SBX-01, R-SBX-04 |
| `/install` | The copy-and-paste snippet. | R-UI-04 |
| `/quality` | The latest evaluation table. | R-UI-05, R-EVL-07 |
| `/embed/<key>` | The widget panel, loaded in an iframe by `widget.js`. Never opened directly by a visitor. | R-WID-01..06 |

Every page has a header (logo, links to Demos, Try, Install, Quality, EN/PT switch) and a footer (link to the source code and to the case study). The demo sites replace the header with the fictional company's own header, so they look like a real customer's site. The EN/PT switch and the footer links follow D-036.

Each demo site shows three or four suggested questions in the widget, set in the tenant config (R-UI-02). Every set must include all three kinds below; the fourth question, if any, is another answerable one. Visitors see the questions without labels.

| Kind | Clínica Serra Clara (documents in Portuguese) | Ridgeline Aero Maintenance (documents in English) |
|---|---|---|
| Answerable, in the documents' language | A question in Portuguese that the clinic's documents answer | A question in English that the FAA documents answer |
| Must be refused | A question in Portuguese the documents do not cover, such as medication advice | A question in English the documents do not cover, such as whether a specific aircraft is airworthy |
| In the other language, answerable | A question in English that the clinic's documents answer | A question in Portuguese that the FAA documents answer |

The exact questions are written with the golden sets (M1), so each one is known to be answered or refused.

## 2. Widget states

The panel is 400 × 640 px at the bottom right on screens 480 px and wider, and full screen below 480 px (R-WID-05). The launcher stays visible when the panel is closed. Every state has one input row at the bottom, except "limit reached", where it is disabled.

Every outcome of `architecture.md` section 5 maps to a state:

| Outcome | State |
|---|---|
| `answered` | 2.4 |
| `partially_verified` | 2.5 |
| `refused_no_evidence` | 2.6 |
| `refused_unverified` | 2.6 |
| `limit_reached` | 2.7 |
| `error` | 2.8 |

### 2.1 Closed

```
                                        ┌──────────────┐
                                        │ ◉ Ask us     │   launcher button
                                        └──────────────┘
```

### 2.2 Open, empty

The first time the panel opens, it runs the Turnstile check before the visitor can send anything (R-ABU-01). The check is usually invisible; when Turnstile shows a challenge, it is shown in place of the suggestions.

```
┌──────────────────────────────────────┐
│ Clínica Serra Clara assistant     ✕  │
│ Answers only from this company's     │
│ documents, with the page as proof.   │
├──────────────────────────────────────┤
│ Try asking:                          │
│ ┌──────────────────────────────────┐ │
│ │ What are the opening hours?      │ │
│ └──────────────────────────────────┘ │
│ ┌──────────────────────────────────┐ │
│ │ Do you accept my health plan?    │ │
│ └──────────────────────────────────┘ │
│ ┌──────────────────────────────────┐ │
│ │ How do I cancel an appointment?  │ │
│ └──────────────────────────────────┘ │
├──────────────────────────────────────┤
│ [ Type your question…        ] [➤]   │
│ 0 / 500                              │
└──────────────────────────────────────┘
```

The counter shows `QUESTION_MAX_CHARS` (R-ABU-08); sending is disabled above it.

### 2.3 Working

Both steps are shown together, as a fixed list with one loading indicator (R-WID-06). The API answers in a single response (D-003), so the widget does not know which step the server is on and does not pretend to: nothing is ticked off and there is no timer. The question stays visible above.

```
│ You: What are the opening hours?     │
│                                      │
│ ◌ Working on it…                     │   loading indicator
│   · Searching the documents          │
│   · Checking the sources             │
```

### 2.4 Answered

Each statement ends with the number of its sources. Source cards follow (section 3). Under the answer: time, tokens and cost (R-ABU-09). When the cost is zero, the footer says "free" instead of an amount (`widget.usage.free`).

```
│ You: What are the opening hours?     │
│                                      │
│ The clinic opens Monday to Friday,   │
│ 7:00 to 19:00 [1]. On Saturdays it   │
│ opens 8:00 to 12:00 [1][2].          │
│                                      │
│ Sources                              │
│ ┌ 1 ─────────────────────────────┐   │
│ │ Patient guide · page 3          │  │
│ │ "Atendimento de segunda a sexta,│  │
│ │ das 7h às 19h…"                 │  │
│ │ Revision 2026-11 · Open PDF ↗   │  │
│ └─────────────────────────────────┘  │
│ ┌ 2 ─────────────────────────────┐   │
│ │ …                               │  │
│ └─────────────────────────────────┘  │
│ 1.8 s · 3,160 tokens · free          │
```

### 2.5 Partially verified

Same as 2.4, with a line above the answer. Statements that failed verification are not shown (R-ANS-03).

```
│ ⚠ Part of the answer could not be    │
│   checked against the documents and  │
│   was removed.                       │
│                                      │
│ The clinic opens Monday to Friday,   │
│ 7:00 to 19:00 [1].                   │
│ Sources …                            │
```

### 2.6 Refused (`refused_no_evidence`, `refused_unverified`)

Both outcomes look the same to the visitor: the information is not in this company's documents (R-ANS-04). If the payload has `related` items, up to three are listed, labeled as possibly related, with no statement (R-ANS-06).

```
│ You: Can I take ibuprofen with this? │
│                                      │
│ ⓘ I couldn't find this in Clínica    │
│   Serra Clara's documents, so I      │
│   won't answer it.                   │
│                                      │
│ Possibly related (not an answer):    │
│ · Patient guide · page 7 ↗           │
│ · Exam preparation · page 2 ↗        │
```

### 2.7 Limit reached

A friendly message and a link to the demo video, never an error page (R-ABU-06). The input row is disabled. Until the video exists, the video sentence is left out and the button links to the home page (`widget.limit.home`).

```
│ ⓘ The demo has reached its limit for │
│   now. Come back later, or watch the │
│   2-minute video of it working.      │
│   [ Watch the video ↗ ]              │
├──────────────────────────────────────┤
│ [ Questions are paused       ] [➤]   │   disabled
```

### 2.8 Error

The question stays in the input so the visitor can send it again.

```
│ ✕ Something went wrong. Your         │
│   question was not answered.         │
│   [ Try again ]                      │
```

## 3. Source card

| Field | Content | Requirement |
|---|---|---|
| Number | The `n` the statements point to | R-ANS-07 |
| Title | Document title | R-ANS-07 |
| Page | Page number as in the PDF file (D-005) | R-ANS-07 |
| Quote | The original excerpt, in the document's language, never translated, in quotation marks | R-ANS-07, R-LNG-02 |
| Revision | The document revision | R-ANS-07 |
| Link | "Open PDF" to `url`, the PDF at that page, in a new tab | R-ANS-07 |

A quote longer than three lines is cut with "Show more". Clicking a source number in the answer scrolls to its card and highlights it.

## 4. Trial page (`/try`)

Four parts, top to bottom. On screens 1024 px and wider, the chat sits to the right of parts 2 and 3.

**1. Notice and acceptance** (R-SBX-01, R-UI-06). Shown before anything else. The Turnstile check runs when the visitor presses Start.

```
┌────────────────────────────────────────────────────────┐
│ Try Crosscheck with your own PDF                       │
│                                                        │
│ Don't upload confidential or personal data. Your files │
│ are processed by an AI provider that may use them.     │
│ Everything is deleted after 24 hours.                  │
│                                                        │
│ [✓] I understand                    [ Start the trial ]│
└────────────────────────────────────────────────────────┘
```

**2. Upload.** A drop zone that also opens the file picker. PDF only. The limits are listed under it, read from the configuration: files, size per file, pages per file, pages in total.

**3. Files and budget** (R-SBX-04).

```
┌────────────────────────────────────────────────────────┐
│ Pages used  ████████████░░░░░░░░  37 of 100            │
│ Files       2 of 5          Deleted in 23 h            │
├────────────────────────────────────────────────────────┤
│ ✓ handbook.pdf      Ready · 32 pages                   │
│ ● manual.pdf        Reading…                           │
│ ◌ policy.pdf        Waiting                            │
│ ✕ scan.pdf          Rejected: no readable text. Is it  │
│                     a scanned image?                   │
└────────────────────────────────────────────────────────┘
```

File status values: Waiting, Reading, Ready (with pages), Rejected (with reason). The reasons follow the validation order of R-SBX-03, plus the parse time limit of R-SBX-06. Their texts are in section 7. A page over `SBX_MAX_CHARS_PER_PAGE` rejects the whole file, with that reason on screen (owner decision, T-005).

**4. Chat.** The same panel as the widget (section 2), inline, active once at least one file is Ready. Suggested questions are not shown; the empty state says "Ask something your PDF answers."

## 5. Quality page (`/quality`)

```
Quality — evaluation of 2026-12-20
Answer model: gemini-3.5-flash-lite · Embedding model: gemini-embedding-001
Golden set: clinic v1, aviation v1

The golden sets and the judging were produced by AI agents. No person reviewed them.

Clinic (n = 60)
| Metric              | Rate | Count  | 95% interval |
|---------------------|------|--------|--------------|
| Correct refusal     | 93%  | 14/15  | 70–99%       |
| Undue refusal       | 4%   | 2/45   | 1–15%        |
| Citation correct    | …    | …      | …            |
| Language correct    | …    | …      | …            |
| Answer correct      | …    | …      | …            |
| Judges disagreed    | —    | 3      | —            |
Cross-language questions: 9 of 10 correct (counts only)

Aviation (n = …)  same table
```

- Header: date, answer model, embedding model, golden-set version, and the statement required by R-EVL-07.
- Each rate shows its count and 95% Wilson interval; cross-language results are counts only (R-EVL-06). Judge disagreements have their own row (R-EVL-05).
- The numbers above are placeholders. The page shows the latest result from `GET /v1/quality`.

## 6. Visual direction

- **Tone.** Calm and documentary, like a reference book. The product's promise is proof, so the sources get as much visual weight as the answer.
- **Density.** Medium. Short lines (about 70 characters in the widget), generous line height, and one idea per block.
- **Type.** Geist Sans for text and Geist Mono for quotes' metadata, numbers and the snippet (the Next.js defaults; no new font). Quotes are set in the text face, in italics, with a left rule.
- **Color.** Neutral greys for everything, plus one accent color for actions (launcher, buttons, links). State colors are used only on the state line: green for verified (the ✓ step and the Ready status), amber for partially verified, neutral grey for refused and limit reached, red only for errors and rejected files.
- **Light and dark.** Both, from the same tokens, following the system setting. Contrast meets WCAG AA in both.
- **Widths.** Checked at 360 px and 1440 px. At 360 px the widget is full screen, the home cards stack, and tables scroll inside their own box, never the page. At 1440 px the content column stops at 1200 px.
- **Accessibility.** Every control reachable by keyboard with a visible focus ring; the panel traps focus while open and closes with Esc; the working steps are announced to screen readers.

## 7. Strings

Pages follow the EN/PT switch. The widget follows the assistant's locale from `GET /v1/assistants/{key}`; answers follow the language of the question (R-LNG-01). Placeholders in braces come from configuration or the payload.

| Key | English | Portuguese |
|---|---|---|
| `nav.demos` | Demos | Demonstrações |
| `nav.try` | Try | Testar |
| `nav.install` | Install | Instalar |
| `nav.quality` | Quality | Qualidade |
| `nav.lang.en` | EN | EN |
| `nav.lang.pt` | PT | PT |
| `footer.source` | Source code | Código-fonte |
| `footer.case_study` | Case study | Estudo de caso |
| `home.title` | Customer-service assistants you can check | Assistentes de atendimento que você pode conferir |
| `home.subtitle` | Every answer shows the document, the page and the original excerpt behind it. No source, no answer. | Cada resposta mostra o documento, a página e o trecho original que a sustentam. Sem fonte, sem resposta. |
| `home.card.clinic.title` | Clinic | Clínica |
| `home.card.clinic.body` | A fictional clinic answering patients from its own guides, in Portuguese. | Uma clínica fictícia que responde pacientes com base nos próprios guias, em português. |
| `home.card.aviation.title` | Aviation | Aviação |
| `home.card.aviation.body` | A fictional aircraft maintenance shop answering from public FAA handbooks, in English. | Uma oficina de manutenção aeronáutica fictícia que responde com base em manuais públicos da FAA, em inglês. |
| `home.card.open` | Open the demo | Abrir a demonstração |
| `home.try` | Try with your PDF | Testar com o seu PDF |
| `notice.clinic` | This clinic is fictional. Its documents were written for this demo. | Esta clínica é fictícia. Os documentos foram escritos para esta demonstração. |
| `notice.aviation` | Ridgeline Aero Maintenance is fictional. This demo uses only public FAA material. Do not use it for operational decisions. | A Ridgeline Aero Maintenance é fictícia. Esta demonstração usa apenas material público da FAA. Não a use para decisões operacionais. |
| `widget.launcher` | Ask us | Pergunte |
| `widget.title` | {name} assistant | Assistente {name} |
| `widget.intro` | Answers only from this company's documents, with the page as proof. | Responde só com base nos documentos desta empresa, com a página como prova. |
| `widget.suggestions` | Try asking: | Experimente perguntar: |
| `widget.placeholder` | Type your question… | Digite sua pergunta… |
| `widget.counter` | {n} / {max} | {n} / {max} |
| `widget.send` | Send | Enviar |
| `widget.close` | Close | Fechar |
| `widget.you` | You | Você |
| `widget.working` | Working on it… | Trabalhando nisso… |
| `widget.step.search` | Searching the documents | Procurando nos documentos |
| `widget.step.check` | Checking the sources | Conferindo as fontes |
| `widget.sources` | Sources | Fontes |
| `widget.partial` | Part of the answer could not be checked against the documents and was removed. | Parte da resposta não pôde ser conferida nos documentos e foi removida. |
| `widget.refused` | I couldn't find this in {name}'s documents, so I won't answer it. | Não encontrei isso nos documentos de {name}, então não vou responder. |
| `widget.related` | Possibly related (not an answer): | Talvez relacionado (não é uma resposta): |
| `widget.limit` | The demo has reached its limit for now. Come back later. | A demonstração atingiu o limite por enquanto. Volte mais tarde. |
| `widget.limit.video_hint` | Or watch the 2-minute video of it working. | Ou assista ao vídeo de 2 minutos dela funcionando. |
| `widget.limit.video` | Watch the video | Assistir ao vídeo |
| `widget.limit.home` | Go to the home page | Ir para a página inicial |
| `widget.limit.paused` | Questions are paused | Perguntas pausadas |
| `widget.error` | Something went wrong. Your question was not answered. | Algo deu errado. Sua pergunta não foi respondida. |
| `widget.retry` | Try again | Tentar de novo |
| `widget.usage` | {seconds} s · {tokens} tokens · ${cost} | {seconds} s · {tokens} tokens · US$ {cost} |
| `widget.usage.free` | {seconds} s · {tokens} tokens · free | {seconds} s · {tokens} tokens · gratuito |
| `source.page` | page {page} | página {page} |
| `source.revision` | Revision {revision} | Revisão {revision} |
| `source.open` | Open PDF | Abrir PDF |
| `source.more` | Show more | Mostrar mais |
| `try.title` | Try Crosscheck with your own PDF | Teste o Crosscheck com o seu PDF |
| `try.notice` | Don't upload confidential or personal data. Your files are processed by an AI provider that may use them. Everything is deleted after {hours} hours. | Não envie dados confidenciais ou pessoais. Seus arquivos são processados por um provedor de IA que pode usá-los. Tudo é apagado depois de {hours} horas. |
| `try.accept` | I understand | Entendi |
| `try.start` | Start the trial | Começar o teste |
| `try.drop` | Drop PDFs here or choose files | Solte os PDFs aqui ou escolha os arquivos |
| `try.limits` | Up to {files} files, {mb} MB and {pages} pages each, {total} pages in total. | Até {files} arquivos, {mb} MB e {pages} páginas cada, {total} páginas no total. |
| `try.pages` | Pages used | Páginas usadas |
| `try.pages.value` | {used} of {max} | {used} de {max} |
| `try.files` | Files | Arquivos |
| `try.expires` | Deleted in {hours} h | Apagado em {hours} h |
| `try.status.waiting` | Waiting | Na fila |
| `try.status.reading` | Reading… | Lendo… |
| `try.status.ready` | Ready · {pages} pages | Pronto · {pages} páginas |
| `try.status.rejected` | Rejected: {reason} | Recusado: {reason} |
| `try.reason.size` | the file is larger than {mb} MB. | o arquivo tem mais de {mb} MB. |
| `try.reason.type` | it isn't a PDF. | não é um PDF. |
| `try.reason.pages` | it has more than {pages} pages. | tem mais de {pages} páginas. |
| `try.reason.page_budget` | it would go over your {total}-page budget. | ultrapassaria seu limite de {total} páginas. |
| `try.reason.no_text` | no readable text. Is it a scanned image? | nenhum texto legível. É uma imagem escaneada? |
| `try.reason.page_chars` | a page has more than {chars} characters of text. | uma página tem mais de {chars} caracteres de texto. |
| `try.reason.text_budget` | it would go over your text budget. | ultrapassaria seu limite de texto. |
| `try.reason.global` | the demo has reached today's upload limit. Try again tomorrow. | a demonstração atingiu o limite de envios de hoje. Tente amanhã. |
| `try.reason.timeout` | it took too long to read. | demorou demais para ser lido. |
| `try.chat.empty` | Ask something your PDF answers. | Pergunte algo que o seu PDF responde. |
| `try.reason.files` | you already have {files} files. | você já tem {files} arquivos. |
| `try.reason.busy` | another file is being read right now. Try again in a moment. | outro arquivo está sendo lido agora. Tente de novo em instantes. |
| `try.reason.other` | it couldn't be processed. Try another file. | não foi possível processá-lo. Tente outro arquivo. |
| `try.error` | The trial couldn't be started. Try again. | Não foi possível começar o teste. Tente de novo. |
| `try.lost` | This trial can no longer be used from this page. Start a new one. | Este teste não pode mais ser usado nesta página. Comece um novo. |
| `install.title` | Add the assistant to your site | Adicione o assistente ao seu site |
| `install.body` | Paste this tag before the closing body tag. | Cole esta tag antes do fechamento do body. |
| `install.copy` | Copy | Copiar |
| `install.copied` | Copied | Copiado |
| `quality.title` | Quality | Qualidade |
| `quality.date` | Evaluation of {date} | Avaliação de {date} |
| `quality.models` | Answer model: {answer} · Embedding model: {embedding} | Modelo de resposta: {answer} · Modelo de embedding: {embedding} |
| `quality.golden` | Golden set: {versions} | Conjunto de referência: {versions} |
| `quality.statement` | The golden sets and the judging were produced by AI agents. No person reviewed them. | Os conjuntos de referência e a avaliação foram produzidos por agentes de IA. Nenhuma pessoa os revisou. |
| `quality.metric.correct_refusal` | Correct refusal | Recusa correta |
| `quality.metric.undue_refusal` | Undue refusal | Recusa indevida |
| `quality.metric.citation` | Citation correct | Citação correta |
| `quality.metric.language` | Language correct | Idioma correto |
| `quality.metric.answer` | Answer correct | Resposta correta |
| `quality.metric.disagreement` | Judges disagreed | Juízes discordaram |
| `quality.col.rate` | Rate | Taxa |
| `quality.col.count` | Count | Contagem |
| `quality.col.interval` | 95% interval | Intervalo de 95% |
| `quality.cross` | Cross-language questions: {correct} of {total} correct | Perguntas em outro idioma: {correct} de {total} corretas |

## 8. Requirement map

| Requirement | Section |
|---|---|
| R-UI-01 | 1, 7 |
| R-UI-02 | 1 |
| R-UI-03 | 4 |
| R-UI-04 | 1, 7 |
| R-UI-05 | 5 |
| R-UI-06 | 1, 4, 7 |
| R-WID-05 | 2, 6 |
| R-WID-06 | 2.3 |
| R-ANS-06 | 2.6 |
| R-ANS-07 | 2.4, 3 |
| R-SBX-04 | 4 |
