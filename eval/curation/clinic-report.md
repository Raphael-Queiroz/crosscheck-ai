# Curation report: clinic showcase (T-014)

Curated on 2026-12-09 by Claude Code, the master curator, following the flow in PRD section 9.1. For the clinic, "research" is replaced by "write the fictional documents". The flow had four steps:
- One writer subagent per document wrote the document and its answerable items.
- A separate subagent checked that the documents agree with each other and wrote the questions that must be refused.
- `app.golden_check` (T-015) checked every quote.
- AGY reviewed every item independently, in a session that had not seen the writing.

No answer from the system was used. The golden set freezes at the end of M1 (`R-EVL-01`).

## 1. Corpus

Clínica Serra Clara is fictional. It is an outpatient clinic in a fictional town. Every name, phone number, health plan and domain in the documents is invented; the domains end in `.example`. The independent review found two of the first health-plan names were real Brazilian brands; all four plan names are now invented (Quaresmeira Saúde, Jardim Serrano Assistência and Coopermédica Serrana take their names from the fictional town; Bem Viver Empresarial is a corporate plan), and a web search in round 2 found no real health plan with these names. The documents are in Portuguese (Brazil), revision 2026-11. They describe how the clinic works and never give medical advice: no medicine, symptom triage, diagnosis or treatment. A question about medicines is therefore the showcase's example of a refusal (`ui-brief`, section 1).

| Slug | Title | Pages | Owns |
|---|---|---|---|
| `guia-do-paciente` | Guia do Paciente | 8 | the clinic, address, hours, contacts, scheduling, arrival and delays, cancellations and absences, minors and companions, accessibility, parking, lost items |
| `convenios-e-valores` | Convênios, Valores e Pagamentos | 6 | health plans and authorizations, private prices, payment, receipts and reimbursement, denied authorizations |
| `preparo-de-exames` | Preparo de Exames | 8 | exams done on site, blood collection hours, preparation for each exam, results |
| `teleconsulta` | Teleconsulta: Como Funciona | 5 | platform, link, equipment, identification, dropped calls, digital documents, when teleconsulta is not offered |
| `privacidade-e-prontuario` | Privacidade, Dados Pessoais e Prontuário | 6 | personal data, who sees the prontuário, retention, copies, rights and the data officer, cameras |

Total: 33 pages.

**Consistency.** The curator wrote a fact sheet first: hours, prices, deadlines, contacts and rules. Every writer had to use it, and each fact has one owning document; the other documents name that document instead of repeating the value.

The curator's audit read all five documents and found no contradictions; the independent review later found two (section 6). The audit did find six tensions, places where two passages could lead to different answers:
- Four were fixed in the sources:
  - the reception hands over printed results but cannot read them: they now go in a sealed envelope;
  - how a private teleconsulta is paid: it is now through the patient portal, before the visit (not by a link, which the privacy document says the clinic never sends);
  - billing after a visit had no plan authorization: it is now paid before the visit;
  - a mention of an outside support laboratory: removed.
- The urgent-care wording was unified to "pronto-socorro".
- One was kept: the teleconsulta link is sent by WhatsApp. The documents say WhatsApp is only for scheduling and confirmations, and sending the link counts as a confirmation.

Seven facts still appear in two documents, with the same values. One example is the photo ID to bring to a visit and to an exam. Section 4 lists what this means for citations.

**Pages.** `seed` builds the PDFs later (T-027). For the cited pages to hold, `D-020` fixes the rules:
- a line holding only `<!-- page -->` ends a page;
- one source page becomes exactly one PDF page;
- Markdown marks are stripped and words are not hyphenated;
- `seed` runs `app.golden_check` on the PDFs it built.

The curation check used a scratch builder with the same rules. No page is blank, duplicated or image-only, because the sources are plain text.

## 2. Size: 50 items

The size uses the same three criteria as aviation (PRD section 9.1).

**Coverage.** There are 35 answerable items, and every one of the 33 pages is cited by at least one item. Each document gets items roughly in proportion to its pages and themes: 9, 7, 8, 5 and 6. Keeping the PRD 9.2 proportions around 35 answerable items gives 50 in total:

| Type | PRD 9.2 (of 40) | Clinic (of 50) |
|---|---|---|
| `direct` | 18 | 23 |
| `hard` | 6 | 7 |
| `unanswerable` | 12 | 15 |
| `cross_language` (question in English) | 4 | 5 |

**Margin of error.** The table shows Wilson 95% half-widths for a rate near 85–90%. "Both showcases" adds the 50 aviation items (T-013).

| Metric | Items, clinic | Margin, clinic | Items, both showcases | Margin, both |
|---|---|---|---|---|
| Accuracy and citation (answerable) | 35 | ±10 to ±12 points | 70 | ±7 to ±8 |
| Correct refusal (unanswerable) | 15 | ±16 to ±18 | 30 | ±11 to ±13 |
| Response language (cross-language) | 5 | count only | 10 | count only |

A corpus of 33 pages would support more questions per page, but more items would not change the type proportions, and they would use more of the daily evaluation capacity. The refusal margin is still wide, and the quality table will say so.

**Cost.** One evaluation round costs about 3 AI calls per item, so 150 calls for 50 items. Evaluation is planned at 100 questions per day (`D-016`), so both showcases fit in one day, or one showcase can run twice a day during tuning.

## 3. Distribution

| Document | `direct` | `hard` | `cross_language` | Answerable |
|---|---|---|---|---|
| `guia-do-paciente` | 6 | 2 | 1 | 9 |
| `convenios-e-valores` | 4 | 2 | 1 | 7 |
| `preparo-de-exames` | 5 | 2 | 1 | 8 |
| `teleconsulta` | 4 | 0 | 1 | 5 |
| `privacidade-e-prontuario` | 4 | 1 | 1 | 6 |
| **Total** | **23** | **7** | **5** | **35** |

The `hard` items cover:
- conditions (the block after two absences, the free follow-up only with the same doctor, installments above R$ 300);
- exceptions (arrival time for a first visit, fasting unless the doctor's request says otherwise, Holter fitted on weekdays only);
- a price rule (only the first copy of the prontuário is free).

The 15 `unanswerable` items are all in Portuguese:
- 3 ask for medical advice: a missed dose, a medicine during pregnancy, a skin rash;
- 12 ask about clinic matters the documents never mention: masks, doctors who speak other languages, how far ahead one can book, loyalty points, reusing a blood sample, teleconsulta from abroad, where the data servers are, smoking area, baby changing table, pharmacy, luggage lockers, bus lines.

For each item, the writer searched every page for several terms and read any page that matched.

## 4. Citations

Seven facts are stated in two documents with the same values, for example "WhatsApp is only for scheduling" in the guide and in the privacy document. An answer that cites the other document is still grounded. Each item lists one page, so the evaluation (T-028, T-029) may count such a citation as wrong. Because of this, the independent review was asked to name every other page that also answers an item. Section 6 records the result.

## 5. Checks

- `app.golden_check` on the full file reports `Summary: 50 items, 35 sources checked, 0 problems` and exits with code 0. Each writer also ran it on its own file.
- The master curator read every item and every audit finding.

## 6. Independent review

AGY reviewed every item from the page files alone, in a session that had not seen the writing, and audited the documents (task file, Review section).

**Round 1: changes requested.** 49 items `ok`, 1 `fix`; three major findings, all fixed:
- Two contradictions the curator's audit missed. A private teleconsulta was paid "by a link sent by e-mail", while the privacy document says the clinic never asks for payment by link: payment is now in the patient portal. Blood collection started at 7h on Saturdays, while the clinic opens at 8h: Saturday collection is now 8h to 10h.
- Two plan names, "Amparo Saúde" and "Vale Saúde", are real Brazilian brands. They are replaced (section 1), and `cl-conv-01` changed with them.
- Minor: the receipt for a teleconsulta is now in the portal; "segunda via de documentos" no longer appears as a charged item; the electrocardiogram is listed among exams that need a plan authorization; the sources and golden files are kept with LF line endings (`.gitattributes`).

**Pages that also answer an item** (for T-028 and T-029):
- `cl-guia-03` (guia p.3) is also answered by privacidade p.2;
- `cl-priv-02` (privacidade p.2) is also answered by guia p.3;
- `cl-conv-02` (convênios p.2) is also answered by guia p.5;
- partial echoes: `cl-guia-05` (teleconsulta p.5, guia p.4), `cl-guia-07` (guia p.4), `cl-tele-02` (teleconsulta p.5).

The judges should also allow for two nuances: `cl-conv-02` has an extra company-name rule for one plan, and `cl-exam-08` notes that less common lab exams may take longer.

**Round 2: approved.** AGY re-read every item, the rework and the rebuilt pages, and found no blocker or major. Its minor notes were this report's wording (now fixed). Two copy details it found do not affect any item: the payment list still names Pix by QR code at the reception (true for visits in person), and the portal password is created at the first visit in person.
