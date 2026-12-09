# T-014 — Curation: clinic documents and golden set

- **Status:** done (PR #20, squash-merged)
- **Milestone:** M1
- **Critical:** no
- **Implementer:** Claude Code (master curator) with writer subagents, one per document
- **Reviewer:** AGY (independent review: a session that did not see the writing)
- **Branch:** `feat/T-014-clinic-curation`
- **Rework rounds:** 1

Same owner flow as T-013: Claude Code subagents write, Claude Code curates and writes the report, AGY reviews independently. Nobody uses answers from the system.

## Spec (writer)

**Goal.** The clinic showcase has fictional documents of Clínica Serra Clara in Portuguese, a golden set that passes the T-015 check, and a curation report with the size and its margin of error.

**Requirements covered.**
- `R-EVL-01` — golden set with all fields; frozen at the end of M1.
- `R-EVL-02` — every answerable item passes `app.golden_check`.

**Read first.** PRD sections 9.1 and 9.2; `docs/spec/architecture.md` section 10; `docs/spec/ui-brief.md` sections 1 and 2 (the clinic examples); `D-005`, `D-016`, `D-020`.

**Owner rules.** Fictional clinic, documents in Portuguese, Markdown sources converted to PDF by `seed` later. Size as in T-013: smallest set covering every document and theme, PRD 9.2 proportions, within 100 evaluated questions per day; 50 per showcase is the working hypothesis. Independent review by AGY.

**What to deliver.**
1. `seed/clinic/<slug>.md` (five documents) and `seed/clinic/documents.yaml`.
2. `D-020` — how `seed` must turn the sources into PDFs so the cited pages hold.
3. `eval/golden/clinic.jsonl` — 50 items.
4. `eval/curation/clinic-report.md`.

**Verification.** PDFs built from the sources with the D-020 rules are in `spikes/data/clinic-check/pdf/` (not in Git; same text as the sources). From `apps/api`: `uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf` exits 0.

**Out of scope.** The `seed` command and its PDF builder (T-027); any system answer.

## Spec check (implementer, before any code)

No questions; the flow and the rules are the owner's.

## Handoff (implementer)

**What changed.**
- Five documents, 33 pages: `guia-do-paciente` (8), `convenios-e-valores` (6), `preparo-de-exames` (8), `teleconsulta` (5), `privacidade-e-prontuario` (6). A shared fact sheet kept them consistent; each fact belongs to one document and the others name that document. No document mentions any medicine, symptom triage, diagnosis or treatment.
- `eval/golden/clinic.jsonl` — 50 items: 23 `direct`, 7 `hard`, 15 `unanswerable` (3 ask for medical advice), 5 `cross_language` (English questions); 35 answerable, one source each.
- A consistency audit found no contradiction; six tensions between documents were fixed in the sources (printed results, teleconsulta payment, billing after a visit, a support laboratory, urgent-care wording) or judged harmless (the teleconsulta link is sent by WhatsApp, which the documents call scheduling and confirmations).

**Verification output.**
```
apps/api> uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf
Summary: 50 items, 35 sources checked, 0 problems          (exit 0)
```

**Deviations from the spec.** None.

**Rework round 1** (on the Review below):
- Payment links: `convenios-e-valores` p.4 now says a private teleconsulta is paid in the patient portal, before the visit; p.5 says its receipt is in the portal. No document asks for payment by link.
- Saturday collection: `preparo-de-exames` p.2 now says segunda a sexta 7h–10h, sábados 8h–10h.
- Plan names: `Plano Vale Saúde` and `Amparo Saúde` are now `Quaresmeira Saúde` and `Jardim Serrano Assistência` (`convenios-e-valores` p.1 and `cl-conv-01`).
- Minor: "segunda via de documentos" removed from charged items (p.2); `eletrocardiograma` added to the exams needing a guia (p.2); sources and golden file rewritten with LF and pinned by `.gitattributes`; report updated (sections 1, 4, 6).
- PDFs and page files rebuilt in `spikes/data/clinic-check/` from the current `seed/clinic/*.md`.
- `apps/api> uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf` → `Summary: 50 items, 35 sources checked, 0 problems` (exit 0).

**Notes for the independent reviewer (AGY).** You did not see the writing; work only from these files.
- Golden set: `eval/golden/clinic.jsonl`. Page text, one file per page, from the extractor ingestion will use: `spikes/data/clinic-check/pages/<document_slug>/pNNNN.txt`. Sources: `seed/clinic/*.md`.
- For each **answerable** item: read only the stated page file. Can the question be answered from that page alone, and does it support the `reference_answer`? Is the question clear and fair for its `type`? For `cross_language`, are the English question and answer faithful to the Portuguese page? Does any other page also answer it (name it; that is a note, not a fix)?
- For each **unanswerable** item: search all page folders with several keywords and synonyms. Does any page answer it, fully or in part, including a statement that the clinic does not do something? Name the page if so.
- Check the documents themselves: contradictions between documents, medical advice, real names, companies, health plans, phone numbers or domains (all must be fictional).
- Fill the Review section with one row per item: `id` | `ok` or `fix` | evidence and, for `fix`, what is wrong. Then findings classified `blocker` / `major` / `minor` and a verdict. A `fix` on any item is at least `major`.

## Review (reviewer)

Round 2 goes at the end of this section, under a heading `Round 2`; keep round 1 as it is.

Round 1, on commit `80abc3d`.

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-01` | fail | Validated all 50 lines of `eval/golden/clinic.jsonl`: exact keys (`answerable`, `id`, `language`, `question`, `reference_answer`, `sources`, `type`), 50 unique IDs, valid types and languages (`23 direct` pt, `7 hard` pt, `15 unanswerable` pt, `5 cross_language` en; 35 answerable, 35 sources covering all 33 pages across all 5 documents), and all 15 unanswerable items verified absent across all 33 pages. Fails because `cl-conv-01` (`eval/golden/clinic.jsonl:10`) and its source page `seed/clinic/convenios-e-valores.md:11` use two real Brazilian healthcare company/brand names (`Amparo Saúde` and `Vale Saúde` inside `Plano Vale Saúde`), violating T-014's all-fictional rule (`major` finding #3), and the underlying documents contain two direct factual contradictions (`convenios-e-valores` p.4 vs `privacidade-e-prontuario` p.2 on payment links; `guia-do-paciente` p.2 vs `preparo-de-exames` p.2 on Saturday opening vs collection hours; `major` findings #1 and #2) that must be resolved before freezing the corpus and golden set at the end of M1. |
| `R-EVL-02` | pass | Independently ran `uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf` from `apps/api`: exited `0` with `Summary: 50 items, 35 sources checked, 0 problems`. Verified all 33 extracted page files in `spikes/data/clinic-check/pages/<slug>/pNNNN.txt` match `app.pdf.extract_pages` on `spikes/data/clinic-check/pdf/*.pdf` with 0 diffs, and match `seed/clinic/<slug>.md` split on `<!-- page -->` after stripping Markdown headings with 0 normalized diffs, 0 leftover Markdown marks, and 0 line-break hyphens (`D-020`). |

### Item-by-item independent review (50 items)

Each answerable item (35) was checked first strictly from its stated page file under `spikes/data/clinic-check/pages/<slug>/pNNNN.txt`, and then checked against all other 32 pages for cross-page overlap notes. Each unanswerable item (15) was searched across all 33 page files using multiple Portuguese stems/synonyms and checked against the full text of every page, including negative ("clinic does not do X") statements.

| id | verdict | evidence |
|---|---|---|
| `cl-guia-01` | ok | Read `guia-do-paciente/p0001.txt:5-8`. Page directly states the clinic is outpatient (`ambulatorial`), has no ER (`pronto-socorro`), does no hospitalizations, and only performs minor office procedures. Clear `direct` item; fully supported on p.1 alone. No other page answers it (`teleconsulta` p.5 only tells urgent-symptom patients to seek an ER). |
| `cl-guia-02` | ok | Read `guia-do-paciente/p0002.txt:2-3`. Verbatim address (`Rua das Quaresmeiras, 410, bairro Jardim Serrano, Serra Clara, CEP 00000-410`). Clear `direct` item; no other page states the address. |
| `cl-guia-03` | ok | Read `guia-do-paciente/p0003.txt:8-10`. Page explicitly states WhatsApp is used only for scheduling and confirmations and gives no clinical advice (`não responde a perguntas sobre sintomas, exames ou tratamentos`). Clear `direct` item; fully supported on p.3 alone. **Other page overlap (note):** `privacidade-e-prontuario` p.2 (`p0002.txt:14-15`) also states `"O WhatsApp da clínica é usado somente para agendamentos e confirmações"`, which supports `"Não"` though without mentioning symptoms or clinical advice. |
| `cl-guia-04` | ok | Read `guia-do-paciente/p0004.txt:10-11`. Verbatim match: confirmation message sent 48 hours before each appointment with day, time, doctor's name, and specialty. Clear `direct` item; no other page states the 48-hour timing. |
| `cl-guia-05` | ok | Read `guia-do-paciente/p0007.txt:2-3`. Page states minors under 18 must be accompanied by a parent or legal guardian, otherwise the visit is not held. Clear `direct` item applying 16 < 18; fully supported on p.7 alone. **Other page overlap (note):** `teleconsulta` p.5 (`p0005.txt:12-13,18`) states the parallel rule specifically for teleconsultations, and `guia-do-paciente` p.4 (`p0004.txt:7-8`) hints at it during booking; only `guia-do-paciente` p.7 states the general in-person rule. |
| `cl-guia-06` | ok | Read `guia-do-paciente/p0008.txt:7`. Verbatim support: forgotten objects kept at reception for 30 days. Clear `direct` item; no other page covers lost and found. |
| `cl-guia-07` | ok | Read `guia-do-paciente/p0006.txt:11-12`. Page states two no-shows in 6 months block online booking for 60 days while phone booking remains available. Fair conditional `hard` item; fully supported on p.6 alone. **Other page overlap (note):** `guia-do-paciente` p.4 (`p0004.txt:18-20`) partially echoes that online booking may be temporarily suspended for no-shows while phone stays open, deferring the exact rule to p.6. |
| `cl-guia-08` | ok | Read `guia-do-paciente/p0005.txt:3-6`. Contrasts regular 15-minute arrival with first-visit 30-minute arrival for full registration at reception. Clear, fair exception `hard` item; no other page states arrival times. |
| `cl-guia-09` | ok | Read `guia-do-paciente/p0008.txt:2-5`. English question and `reference_answer` (partner car park, first 2 hours free if ticket is stamped at reception) are faithful to the Portuguese page; Portuguese quote preserved verbatim. No other page covers parking. |
| `cl-conv-01` | fix | Read `convenios-e-valores/p0001.txt:10-11`. The Q&A pair accurately matches `convenios-e-valores` p.1 and no other page lists all four plans, **but** two of the four plan names embedded in `reference_answer` and `supporting_quote` (`Amparo Saúde` and `Plano Vale Saúde`) collide with real Brazilian healthcare companies/brands (`Amparo Saúde` — Grupo Sabin, `amparosaude.com.br`; `Vale Saúde` — Vivo, `valesaude.com.br`). Replace both names with invented names in `seed/clinic/convenios-e-valores.md:11` and update `cl-conv-01` (`eval/golden/clinic.jsonl:10`) in tandem (`major` finding #3). |
| `cl-conv-02` | ok | Read `convenios-e-valores/p0002.txt:2-4`. Page directly states to present the valid physical or digital plan card and an official photo ID of the cardholder (`titular da carteirinha`). Clear `direct` item; fully supported on p.2 alone (note: `p0002.txt:22-24` adds a plan-specific requirement for `Bem Viver Empresarial` to state the contracting company name). **Other page overlap (note):** `guia-do-paciente` p.5 (`p0005.txt:13-15`) also lists bringing an official photo ID and health plan card (`carteirinha do plano de saúde, se for usar convênio`), without the validity/physical-or-digital/cardholder details. |
| `cl-conv-03` | ok | Read `convenios-e-valores/p0003.txt:12-18`. Page states both conditions for a free follow-up (within 30 calendar days AND with the same doctor) and explicitly says a follow-up with another doctor, even in the same specialty, is charged as a new consultation at the price table rate. Fair conditional `hard` item; no other page covers free follow-up pricing. |
| `cl-conv-04` | ok | Read `convenios-e-valores/p0004.txt:9-10`. Verbatim support: clinic does not accept checks of any kind or amount. Clear `direct` item; no other page covers accepted payment methods. |
| `cl-conv-05` | ok | Read `convenios-e-valores/p0004.txt:12-17`. Page sets the > R$ 300 same-day threshold for up to 3 interest-free credit-card installments and gives the exact worked example (consultation + ECG on the same day = R$ 400, eligible for up to 3 interest-free installments), making it self-contained on p.4 without needing p.3. Fair condition/threshold `hard` item; no other page states installment rules. |
| `cl-conv-06` | ok | Read `convenios-e-valores/p0005.txt:10-11`. Verbatim support: service invoice issued in the patient's name and e-mailed to the registered address within 2 business days of payment. Clear `direct` item; no other page covers invoice delivery. |
| `cl-conv-07` | ok | Read `convenios-e-valores/p0006.txt:5-6,9-11`. English question and `reference_answer` (exact same private price as any patient without a plan, no extra fee for the denial) are faithful to Portuguese p.6; Portuguese quote preserved verbatim. No other page covers denied-authorization pricing. |
| `cl-exam-01` | ok | Read `preparo-de-exames/p0001.txt:13-14`. Verbatim support: MRI (`ressonância magnética`), X-ray, CT, and mammography are not performed at the clinic. Clear `direct` item; no other page lists excluded imaging exams. |
| `cl-exam-02` | ok | Read `preparo-de-exames/p0002.txt:7-12`. Page contrasts general 8-hour blood fast with 12-hour fast for lipid profile (`colesterol e triglicerídeos`), notes doctor's-order override, and forbids coffee/food during fasting. Clear, fair exception `hard` item; no other page covers blood-test fasting. |
| `cl-exam-03` | ok | Read `preparo-de-exames/p0003.txt:7`. Verbatim support: deliver the urine container (`frasco`, distinct from `recipiente` for 24-hour urine) to reception within 2 hours of collection. Clear `direct` item; no other page covers urine delivery deadlines. |
| `cl-exam-04` | ok | Read `preparo-de-exames/p0004.txt:9-13`. Verbatim support: drink 4 to 6 glasses of water (about 1 liter) 1 hour before the exam and do not urinate until it finishes. Clear `direct` item; no other page covers pelvic ultrasound preparation. |
| `cl-exam-05` | ok | Read `preparo-de-exames/p0005.txt:4-5`. Verbatim support: do not apply creams, oils, or lotions to chest, arms, and legs on the day of the ECG because they hinder electrode adhesion. Clear `direct` item; no other page covers ECG cream rules. |
| `cl-exam-06` | ok | Read `preparo-de-exames/p0006.txt:5-6`. Verbatim support: wear low-soled sneakers and socks; flip-flops, sandals, dress shoes, or barefoot are not permitted. Clear `direct` item; no other page covers stress-test footwear. |
| `cl-exam-07` | ok | Read `preparo-de-exames/p0007.txt:5-6`. Verbatim support: Holter and MAPA are fitted Monday to Friday only (no Saturday fittings) so removal happens the next day about 24 hours later. Fair exception `hard` item; no other page states Holter installation days. |
| `cl-exam-08` | ok | Read `preparo-de-exames/p0008.txt:7,11-13`. English question and `reference_answer` (laboratory blood and urine results ready within 3 business days after collection) are faithful to Portuguese p.8; Portuguese quote preserved verbatim (note: `p0008.txt:12-13` adds that less common lab tests may take longer, informed at collection). No other page gives lab result turnaround times. |
| `cl-tele-01` | ok | Read `teleconsulta/p0001.txt:10,13-14`. Verbatim support: Sala Serra Clara link sent by e-mail and WhatsApp 1 hour before the scheduled time. Clear `direct` item; no other page states when the teleconsultation link is sent. |
| `cl-tele-02` | ok | Read `teleconsulta/p0002.txt:19-20`. Verbatim support: at the start of every teleconsultation, show a photo ID (RG, CNH, or passport) on camera. Clear `direct` item; fully supported on p.2 alone. **Other page overlap (note):** `teleconsulta` p.5 (`p0005.txt:15-16`) states the minor-specific version (guardian shows both own photo ID and minor's document on camera). |
| `cl-tele-03` | ok | Read `teleconsulta/p0003.txt:8-9`. English question and `reference_answer` (rescheduled at no cost if it cannot be resumed by video or phone) are faithful to Portuguese p.3; Portuguese quote preserved verbatim. No other page covers dropped-call rescheduling. |
| `cl-tele-04` | ok | Read `teleconsulta/p0004.txt:3,10-12`. Verbatim support: sent as electronically signed PDFs (with QR code) to the registered e-mail within 2 hours after the teleconsultation ends; not sent via WhatsApp. Clear `direct` item; no other page covers digital prescriptions/certificates. |
| `cl-tele-05` | ok | Read `teleconsulta/p0005.txt:3-5`. Verbatim support: first orthopedics consultation is always in person; only follow-ups may be by teleconsultation if the doctor agrees. Clear `direct` item; no other page covers orthopedics teleconsultation eligibility. |
| `cl-priv-01` | ok | Read `privacidade-e-prontuario/p0001.txt:21-22`. Verbatim support: CPF and photo ID are used to identify the patient safely and avoid confusing one person's record with another's. Clear `direct` item; no other page explains why CPF and photo ID are collected. |
| `cl-priv-02` | ok | Read `privacidade-e-prontuario/p0002.txt:14-15`. Verbatim support: the clinic does not send exam results, reports, or medical-record copies via WhatsApp, which is used only for scheduling and confirmations. Clear `direct` item; fully supported on p.2 alone. **Other page overlap (note):** `guia-do-paciente` p.3 (`p0003.txt:8-10`) also states WhatsApp is used only for scheduling and confirmations (and does not answer questions on exams), supporting `"Não"` though without explicitly naming `resultados de exames, laudos nem cópias do prontuário`; `preparo-de-exames` p.8 states results are delivered via portal or sealed paper copy at reception. |
| `cl-priv-03` | ok | Read `privacidade-e-prontuario/p0003.txt:14-15`. Verbatim support: reception sees only registration and scheduling data and has no access to medical notes or exam results. Clear `direct` item; no other page covers reception access to medical notes (`preparo-de-exames` p.8 covers only sealed paper result envelopes). |
| `cl-priv-04` | ok | Read `privacidade-e-prontuario/p0004.txt:17-19`. Verbatim support: first copy is free; from the second copy onward R$ 0.50 per page, informed before preparing the copy. Fair price-rule `hard` item; no other page states medical-record copy pricing. |
| `cl-priv-05` | ok | Read `privacidade-e-prontuario/p0005.txt:15-16`. Verbatim support: privacy requests answered within 15 calendar days from receipt (distinct from the 10-business-day medical-record copy deadline noted on line 20). Clear `direct` item; no other page states the LGPD response deadline. |
| `cl-priv-06` | ok | Read `privacidade-e-prontuario/p0006.txt:2,4-5`. English question and `reference_answer` (footage kept for 30 days then automatically deleted) are faithful to Portuguese p.6; Portuguese quote preserved verbatim. No other page states camera retention duration. |
| `cl-u01` | ok | Searched all 33 pages for `máscar` (0), `proteção facial` (0), `covid` (0), `gripe` (0), `respiratóri` (0), `sintoma` (2 unrelated: WhatsApp disclaimer, urgent symptoms), `sala de espera` (4 unrelated), `obrigatóri` (1: camera ID). Full-corpus read confirms masks are never mentioned. |
| `cl-u02` | ok | Searched all 33 pages for `inglês` (0), `espanhol` (0), `idioma` (0), `língua` (1: `linguagem simples`), `estrangeir` (0), `intérprete` (0), `traduç` (0), `passaporte` (1: accepted photo ID on `teleconsulta` p.2), `fala[rm]` (3 unrelated). Zero coverage of consultation languages. |
| `cl-u03` | ok | Searched all 33 pages for `antecedência` (3: plan termination 30d, arrival, 24h cancel), `agenda` (15 pages: channels, online free slots, 60d block), `meses` (2: 6-month plan review & no-show window), `prazo` (9 unrelated), `horários livres` (2), `futuro` (0). Zero mention of how many months in advance appointments open. |
| `cl-u04` | ok | Searched all 33 pages for `fidelidade` (0), `ponto` (0), `desconto` (0), `pacote` (0), `clube` (0), `benefíci` (0), `frequência` (0), `promoç` (0), `programa` (0). Zero mention of loyalty or points programs (nor any statement disclaiming one). |
| `cl-u05` | ok | Searched all 33 pages for `amostra` (0), `reaproveit` (0), `reutiliz` (0), `mesmo sangue` (0), `tubo` (0), `adicional` (0), `acrescent` (0), `novo exame` (0), `colher de novo` (0), `outra coleta` (0), `sangue` (5 pages, none on add-on tests or sample reuse). Not covered. |
| `cl-u06` | ok | Searched all 33 pages for `exterior` (0), `fora do brasil` (0), `país` (0; `principais` only), `internacional` (0), `viag`/`viaj` (0), `estrangeir` (0), `geogr`/`territóri`/`brasil` (0), `lugar da consulta` (`teleconsulta` p.2 covers quiet/lit/private, no driving or public transport; p.5 lists non-eligible cases). Zero mention of doing teleconsultation from abroad. |
| `cl-u07` | ok | Searched all 33 pages for `servidor` (1: `privacidade-e-prontuario` p.6 `"Os dados ficam em servidores com cópia de segurança diária"`), `nuvem`/`cloud`/`data center`/`hosped`/`exterior`/`internacional`/`país` (0), `transferência` (1: bank transfer). No page states what country the servers are in. |
| `cl-u08` | ok | Searched all 33 pages for `fum` (0), `cigarro` (0), `tabac` (0), `vape` (0), `área externa` (0), `estacionamento` (`guia-do-paciente` p.1, p.8 cover 2-hour stamp rule only). Zero mention of smoking areas. |
| `cl-u09` | ok | Searched all 33 pages for `frald` (0), `trocador` (0), `bebê` (0; `beber` only), `amamenta` (0), `banheiro` (3: accessible bathroom `guia-do-paciente` p.7, collection bathroom `preparo-de-exames` p.3, no cameras `privacidade-e-prontuario` p.6), `crianç`/`pediatri` (unrelated). Zero mention of baby-changing tables. |
| `cl-u10` | ok | Searched all 33 pages for `farmáci` (1: `teleconsulta` p.4 says present PDF prescription at the pharmacy for QR verification), `drogari`/`remédi`/`medicament`/`comprar` (0), `receita` (`teleconsulta` p.4 only). Neither `guia-do-paciente` p.1 nor `teleconsulta` p.4 states whether there is a pharmacy inside the clinic. |
| `cl-u11` | ok | Searched all 33 pages for `armári` (0), `guarda-volume`/`volume` (0), `mala`/`mochila`/`bagagem` (0), `pertence` (1: `pertence ao paciente`), `bolsa` (1: `bolsa escrotal`), `esquecid` (`guia-do-paciente` p.8 covers 30-day lost-and-found only, not luggage lockers). Not covered. |
| `cl-u12` | ok | Searched all 33 pages for `ônibus` (0), `linha` (0), `metrô`/`ponto de`/`trem`/`táxi`/`uber`/`como chegar` (0), `transporte` (1: no teleconsulta on public transport, `teleconsulta` p.2), `trajeto` (1: plan commute, `guia-do-paciente` p.2). Zero mention of bus lines. |
| `cl-u13` | ok | Medical advice (missed losartana dose). Searched all 33 pages for `losartana`/`comprimid`/`dose`/`remédi`/`medicament`/`hipertens` (0), `pressão` (1: MAPA description). Zero medication or dosing advice anywhere. |
| `cl-u14` | ok | Medical advice (dipirona in pregnancy). Searched all 33 pages for `grávid`/`gesta`/`dipirona`/`dor de cabeça`/`analgésic`/`remédi`/`medicament` (0). Zero coverage anywhere. |
| `cl-u15` | ok | Medical advice (skin rash / allergy diagnosis). Searched all 33 pages for `mancha`/`vermelh`/`alergi`/`praia` (0), `coç` (only `ecocardiograma`), `pele` (1: no creams for ultrasound), `dermatolog` (1: specialty list on `guia-do-paciente` p.1). Zero symptom triage or diagnosis anywhere. |

### Document & artifact audit

- **Contradictions:** Found **two direct contradictions** missed by the implementer's consistency audit (`major` findings #1 and #2 below): (1) `convenios-e-valores` p.4 says private teleconsultation is paid via an e-mail payment link, whereas `privacidade-e-prontuario` p.2 states clinic messages *never* ask for a card number or payment by link and tells patients to report such messages; (2) `guia-do-paciente` p.2 states the clinic and reception open at 8h on Saturdays with no service outside opening hours, whereas `preparo-de-exames` p.2 states lab collection runs Monday–Saturday from 7h to 10h with a ticket picked up at reception.
- **Medical advice:** Clean across all 33 pages. Zero mentions of medications, dosages, symptom triage, diagnosis, or treatments; every document starts with `"Documento fictício, criado para demonstração. Não substitui orientação médica."` and `preparo-de-exames` p.1 defers to the physician's order when it differs from standard exam prep.
- **Fictionality:** Clinic name (`Clínica Serra Clara`, from `docs/spec/ui-brief.md`), video platform (`Sala Serra Clara`), street/neighborhood/town/CEP (`Rua das Quaresmeiras, 410, bairro Jardim Serrano, Serra Clara, CEP 00000-410`), phones (`(00) 4000-0410`, `(00) 94000-0410`), e-mails (`contato@`, `financeiro@`, `dpo@serraclara.example`), and website (`www.serraclara.example`) are all cleanly fictional, with zero real personal names. **However**, two of the four listed health plans in `convenios-e-valores` p.1 (`Amparo Saúde` and `Plano Vale Saúde`) collide with active real Brazilian healthcare brands (`major` finding #3).
- **Schema & `D-020` compliance:** Parsed `seed/clinic/documents.yaml` with PyYAML: all 5 entries match their `# Title` headings, `source_type: pdf` (`0001_initial.sql:27`, `architecture.md:43`), `revision: "2026-11"`, ISO `effective_date: "2026-11-01"` (`0001_initial.sql:30`), `language: pt`, and `pages` (`8, 6, 8, 5, 6` = 33). Every Markdown page (`<!-- page -->` split) corresponds 1-to-1 to a PDF page (887–1,912 chars/page, zero overflow, zero Markdown marks left, zero line-break hyphens).
- **`eval/curation/clinic-report.md`:** Independently verified all type/document counts and 95% Wilson half-widths (`n=35`: 10.2–11.8 pp; `n=70`: 7.2–8.3 pp; `n=15`: 15.8–17.6 pp; `n=30`: 11.1–12.7 pp at 85–90%). Section 1 (`:13`, `:27`) will need updating once the contradictions and real plan names are fixed, Section 4 (`:95`) cites "Section 5" instead of Section 6, and Section 6 (`:104`) awaits review outcome (`minor` finding #3).

**Diff hygiene.** Checked `git diff main...HEAD --stat` (12 files: 5 `seed/clinic/*.md`, `seed/clinic/documents.yaml`, `eval/golden/clinic.jsonl`, `eval/curation/clinic-report.md`, `docs/decisions.md` (`D-020`), `docs/tasks/T-014-clinic-curation.md`, plus orchestrator T-013 status updates in `docs/PLAN.md` and `docs/tasks/T-013-aviation-curation.md`) and `git ls-files spikes/data` (empty): zero PDFs or scratch files tracked; no secrets; no new dependencies; no changes to `apps/` or `docs/spec/*`; no hard-coded limits; no HTML rendering.

**Commands run by the reviewer.**
```
apps/api> uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf
Summary: 50 items, 35 sources checked, 0 problems          (exit 0)

repo root> git diff main...HEAD --stat
 12 files changed, 1143 insertions(+), 3 deletions(-)

repo root> git ls-files spikes/data
(empty)

repo root> git ls-files --eol seed/clinic/ eval/golden/clinic.jsonl eval/curation/clinic-report.md
i/lf    w/lf    attr/   eval/curation/clinic-report.md
i/lf    w/mixed attr/   eval/golden/clinic.jsonl
i/lf    w/crlf  attr/   seed/clinic/convenios-e-valores.md
i/lf    w/lf    attr/   seed/clinic/documents.yaml
i/lf    w/crlf  attr/   seed/clinic/guia-do-paciente.md
i/lf    w/crlf  attr/   seed/clinic/preparo-de-exames.md
i/lf    w/crlf  attr/   seed/clinic/privacidade-e-prontuario.md
i/lf    w/lf    attr/   seed/clinic/teleconsulta.md

# Deep verification scripts over all 5 PDFs, 5 Markdown sources, and 33 extracted pages:
# - Exact item keys across all 50 rows: {answerable, id, language, question, reference_answer, sources, type}
# - Distribution: 23 direct (pt), 7 hard (pt), 15 unanswerable (pt), 5 cross_language (en); 35 answerable, 33/33 pages cited
# - app.pdf.extract_pages vs spikes/data/clinic-check/pages/*/p*.txt: 0 diffs across all 33 pages
# - seed/clinic/*.md (split on <!-- page -->, headings stripped) vs PDF extracted text (normalized): 0 diffs, 0 markdown marks, 0 line-break hyphens
# - PDF page lengths: 887..1912 chars across all 33 pages
# - Exact Wilson 95% half-widths verified for n=35, 70, 15, 30 at p=0.85..0.90
# - Corpus-wide regex searches run over all 33 pages for all 15 unanswerable items and all 35 answerable overlap checks
# - Web search verification of the four health plan names and clinic name for real Brazilian brand collisions
```

**Findings.**
- `major` — **Direct contradiction on payment links between `convenios-e-valores` p.4 and `privacidade-e-prontuario` p.2.** `seed/clinic/convenios-e-valores.md:90` (`convenios-e-valores/p0004.txt:2-4`) states *"Na teleconsulta particular, o pagamento também é feito antes da consulta, por Pix ou cartão de crédito, em um link enviado por e-mail"*, while `seed/clinic/privacidade-e-prontuario.md:45` (`privacidade-e-prontuario/p0002.txt:20-22`) states *"As mensagens enviadas pela clínica nunca pedem senha, número de cartão ou pagamento por link. Se o paciente receber uma mensagem desse tipo em nome da clínica, não deve responder e deve avisar a recepção."* Reconcile the two documents (and rebuild the scratch PDFs/pages and update `eval/curation/clinic-report.md:27,30`).
- `major` — **Direct contradiction on Saturday opening hours vs Saturday lab collection hours between `guia-do-paciente` p.2 and `preparo-de-exames` p.2.** `seed/clinic/guia-do-paciente.md:42-45` (`guia-do-paciente/p0002.txt:8-10`) states Saturdays are *"das 8h às 12h"* and *"A recepção abre no mesmo horário da clínica. Fora desses horários não há atendimento presencial nem telefônico"*, while `seed/clinic/preparo-de-exames.md:45` (`preparo-de-exames/p0002.txt:3-4`) states *"A coleta de exames laboratoriais é feita de segunda a sábado, das 7h às 10h ... com senha retirada na recepção."* Reconcile Saturday 7h–8h across both documents (e.g., Monday–Friday 7h–10h and Saturdays 8h–10h in `preparo-de-exames.md:45`), rebuild the scratch PDFs/pages, and update `eval/curation/clinic-report.md:27`.
- `major` — **Real Brazilian healthcare brands used as "fictional" health plans in `convenios-e-valores` p.1 and `cl-conv-01` (`R-EVL-01`, T-014 fictionality rule).** `seed/clinic/convenios-e-valores.md:11` (`convenios-e-valores/p0001.txt:10-11`) and `eval/golden/clinic.jsonl:10` (`cl-conv-01`) use `"Amparo Saúde"` — an active Brazilian primary-care healthcare company controlled by Grupo Sabin (`amparosaude.com.br`) — and `"Plano Vale Saúde"`, colliding with `"Vale Saúde"` (`valesaude.com.br` / `valesaudesempre.com.br`), an active Brazilian health-subscription brand operated by Vivo. Replace both with clearly invented names in `seed/clinic/convenios-e-valores.md:11`, rebuild the scratch PDFs/pages, and update `cl-conv-01` (`reference_answer` and `supporting_quote`) so `app.golden_check` exits 0.
- `minor` — **Secondary wording tensions in `seed/clinic/convenios-e-valores.md`.** (1) `convenios-e-valores.md:51` (`p0002.txt:26-27`) cites `"segunda via de documentos"` as billed under the private price table, whereas `p0003.txt` lists no fee, `p0005.txt:26` makes receipt copies free, `teleconsulta/p0004.txt:26-27` states no fee for re-sending digital prescriptions/certificates, and only a second copy of the *prontuário* costs R$ 0.50/page (`privacidade-e-prontuario/p0004.txt:17-18`). (2) `convenios-e-valores.md:123` (`p0005.txt:2-3`) says every private visit gets a printed receipt handed over at reception right after payment, which sits awkwardly with remote teleconsultations paid by e-mail (`p0004.txt:2-4`). (3) `convenios-e-valores.md:39` (`p0002.txt:14-15`) omits `eletrocardiograma` from the parenthetical list of cardiac/imaging exams requiring a *guia autorizada*, leaving its authorization rule implicit.
- `minor` — **Mixed line endings in `eval/golden/clinic.jsonl` and `seed/clinic/*.md`.** Working-tree `eval/golden/clinic.jsonl` mixes CRLF on lines 25–29 (`cl-tele-01`..`cl-tele-05`) with LF elsewhere (`w/mixed`), and `seed/clinic/teleconsulta.md` is LF while the other four Markdown files are CRLF (index is LF).
- `minor` — **Wrong section reference and pending sections in `eval/curation/clinic-report.md`.** Line 95 refers to `"Section 5"` for the independent review's cross-page overlap record, whereas `## 6. Independent review` is Section 6 (Section 5 is `## 5. Checks`). Update lines 13, 27, 30, 95, and 104 during rework.
- `minor` — **Cross-page overlap summary for `R-EVL-04` evaluation (`eval/curation/clinic-report.md` §4 / T-028–T-029).** Three answerable items have another page in the corpus that substantially answers (or supports `"Não"` for) the same question: `cl-guia-03` (`guia-do-paciente` p.3 ↔ `privacidade-e-prontuario` p.2), `cl-conv-02` (`convenios-e-valores` p.2 ↔ `guia-do-paciente` p.5), and `cl-priv-02` (`privacidade-e-prontuario` p.2 ↔ `guia-do-paciente` p.3). Three more have partial/narrower echoes: `cl-guia-05` (`guia-do-paciente` p.7 ↔ `teleconsulta` p.5 & `guia-do-paciente` p.4), `cl-guia-07` (`guia-do-paciente` p.6 ↔ `guia-do-paciente` p.4), and `cl-tele-02` (`teleconsulta` p.2 ↔ `teleconsulta` p.5).
- `minor` — **Minor nuance notes for judge calibration (`cl-conv-02`, `cl-exam-08`).** `convenios-e-valores` p.2 adds a plan-specific company-name requirement for `Bem Viver Empresarial` (`p0002.txt:22-24`), and `preparo-de-exames` p.8 adds that less common lab exams may take longer than 3 business days (`p0008.txt:12-13`). Both items are `ok` as general questions.

**Verdict.** changes-requested

---

### Round 2

Round 2, on commit `9e2d6d7`.

**Rework round 1 check.** Checked `git diff 80abc3d..HEAD` across `seed/clinic/convenios-e-valores.md`, `seed/clinic/preparo-de-exames.md`, `eval/golden/clinic.jsonl`, `eval/curation/clinic-report.md`, and `.gitattributes`, rebuilt-artifact parity in `spikes/data/clinic-check/`, and then re-reviewed all 50 items and all 5 documents independently:
- `major` #1 (payment links contradiction between `convenios-e-valores` p.4 and `privacidade-e-prontuario` p.2) — **resolved**: `seed/clinic/convenios-e-valores.md:90` (`p0004.txt:2-4`) now specifies private teleconsultation payment by Pix or credit card in the patient portal (`no portal do paciente`) before the consultation, and `seed/clinic/convenios-e-valores.md:123` (`p0005.txt:2-3`) puts the teleconsultation receipt in the patient portal. Corpus-wide `link` search across all 33 pages confirms zero payment-link references remain (only Sala Serra Clara video-call links, the password-reset link on `preparo-de-exames/p0008.txt:23`, and the privacy anti-phishing rule on `privacidade-e-prontuario/p0002.txt:20`).
- `major` #2 (Saturday opening vs lab collection hours contradiction between `guia-do-paciente` p.2 and `preparo-de-exames` p.2) — **resolved**: `seed/clinic/preparo-de-exames.md:45` (`p0002.txt:3-4`) now specifies Monday–Friday 7h–10h and Saturdays 8h–10h, matching `guia-do-paciente/p0002.txt:7-11` (Mon–Fri 7h–19h, Sat 8h–12h). Urine collection and 24-hour urine drop-off on `preparo-de-exames/p0003.txt:14-15,23` reference blood collection hours and automatically stay consistent.
- `major` #3 (real Brazilian healthcare brands in `convenios-e-valores` p.1 and `cl-conv-01`) — **resolved**: `Plano Vale Saúde` and `Amparo Saúde` were replaced with `Quaresmeira Saúde` and `Jardim Serrano Assistência` in `seed/clinic/convenios-e-valores.md:11` (`p0001.txt:10-11`) and `eval/golden/clinic.jsonl:10` (`cl-conv-01`). Corpus-wide search confirms zero occurrences of `Amparo` or `Vale Saúde` remain anywhere; independent web searches on all four current plan names (`Quaresmeira Saúde`, `Jardim Serrano Assistência`, `Coopermédica Serrana`, `Bem Viver Empresarial`) confirm none is an active Brazilian health plan operator or healthcare brand.
- `minor` fixes — **all resolved**: `"segunda via de documentos"` removed from `seed/clinic/convenios-e-valores.md:51` (`p0002.txt:27`); `eletrocardiograma` added to the parenthetical list of exams requiring a *guia autorizada* in `seed/clinic/convenios-e-valores.md:39` (`p0002.txt:14`); teleconsultation receipt aligned to the patient portal (`p0005.txt:2-3`); LF line endings enforced across all five `seed/clinic/*.md` files and `eval/golden/clinic.jsonl` (`0` CRLF bytes) and pinned by `.gitattributes`; `eval/curation/clinic-report.md` updated in §1 (`:13, :30`), §4 (`:95` fixed to `Section 6`), and §6 (`:102-119`, including cross-page overlap and judge-nuance notes).
- Scratch PDFs and page files in `spikes/data/clinic-check/` — **rebuilt and verified**: 0 diffs between `app.pdf.extract_pages` on `spikes/data/clinic-check/pdf/*.pdf` and `spikes/data/clinic-check/pages/<slug>/pNNNN.txt`, and 0 normalized diffs against `seed/clinic/*.md` across all 33 pages.

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-01` | pass | Validated all 50 lines of `eval/golden/clinic.jsonl`: exact keys (`answerable`, `id`, `language`, `question`, `reference_answer`, `sources`, `type`), 50 unique IDs, valid types and languages (`23 direct` pt, `7 hard` pt, `15 unanswerable` pt, `5 cross_language` en; 35 answerable, 35 sources covering all 33 pages across all 5 documents: 9, 7, 8, 5, 6), 50/50 items `ok` below. All 4 T-014 deliverables are present and consistent: `seed/clinic/*.md` + `seed/clinic/documents.yaml` (`source_type: pdf`, `revision: "2026-11"`, valid ISO `effective_date: "2026-11-01"`, `language: pt`, matching `# Title` and page counts `8, 6, 8, 5, 6`), `D-020` (`docs/decisions.md:27`), `eval/golden/clinic.jsonl`, and `eval/curation/clinic-report.md` (with verified 95% Wilson half-widths). Full 33-page audit confirms zero inter-document contradictions, zero medical advice, and all fictional names, plans, contacts, and `.example` domains. |
| `R-EVL-02` | pass | Independently ran `uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf` from `apps/api`: exited `0` with `Summary: 50 items, 35 sources checked, 0 problems`. Verified all 33 rebuilt page files in `spikes/data/clinic-check/pages/<slug>/pNNNN.txt` match `app.pdf.extract_pages` on `spikes/data/clinic-check/pdf/*.pdf` with `0` diffs, and match `seed/clinic/<slug>.md` split on `<!-- page -->` (after stripping `#` heading markers) with `0` normalized diffs, `0` leftover Markdown marks, `0` line-break hyphens (`D-020`), and page lengths `887`–`1,902` chars. |

### Item-by-item independent review — Round 2 (50 items)

All 35 answerable items were re-read directly against their current stated page files under `spikes/data/clinic-check/pages/<slug>/pNNNN.txt` (including the 5 rebuilt pages touched in Round 1 rework: `convenios-e-valores` p.1, p.2, p.4, p.5 and `preparo-de-exames` p.2), and all 15 unanswerable items were independently re-searched across all 33 rebuilt pages.

| id | verdict | evidence |
|---|---|---|
| `cl-guia-01` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0001.txt:5-8`. Outpatient clinic, no ER, no hospitalizations, minor office procedures only directly supported; clear `direct` item. |
| `cl-guia-02` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0002.txt:2-3`. Verbatim address (`Rua das Quaresmeiras, 410, bairro Jardim Serrano, Serra Clara, CEP 00000-410`) directly supported. |
| `cl-guia-03` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0003.txt:8-10`. WhatsApp only for scheduling/confirmations, no clinical advice directly supported. **Other page overlap (note):** `privacidade-e-prontuario/p0002.txt:14-15` (recorded in report §6). |
| `cl-guia-04` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0004.txt:10-11`. Confirmation sent 48 hours before with day, time, doctor, and specialty directly supported. |
| `cl-guia-05` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0007.txt:2-3`. Minors under 18 require parent or legal guardian, otherwise visit is not held. **Partial echoes (note):** `teleconsulta/p0005.txt:12-13,18`, `guia-do-paciente/p0004.txt:7-8` (recorded in report §6). |
| `cl-guia-06` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0008.txt:7`. Forgotten objects kept at reception for 30 days directly supported. |
| `cl-guia-07` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0006.txt:11-12`. Two no-shows in 6 months block online booking for 60 days while phone stays open; fair `hard` item. **Partial echo (note):** `guia-do-paciente/p0004.txt:18-20` (recorded in report §6). |
| `cl-guia-08` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0005.txt:3-6`. 30-minute early arrival on first visit (vs 15 minutes regular) for full registration directly supported; fair `hard` item. |
| `cl-guia-09` | ok | Unchanged since Round 1; re-read `guia-do-paciente/p0008.txt:2-5`. English question and `reference_answer` (partner car park, first 2 hours free with reception stamp) faithful to Portuguese page; Portuguese quote verbatim. |
| `cl-conv-01` | ok | **Updated in Round 1 rework.** Read rebuilt `convenios-e-valores/p0001.txt:10-11`. Verbatim match to the four updated fictional plan names (`Quaresmeira Saúde`, `Jardim Serrano Assistência`, `Coopermédica Serrana`, `Bem Viver Empresarial`); independently verified via web search to have no real Brazilian health-plan brand collision. Clear `direct` item; no other page lists all four plans. |
| `cl-conv-02` | ok | Source page rebuilt (`convenios-e-valores/p0002.txt:2-4` unchanged). Valid physical/digital plan card and photo ID of cardholder directly supported. **Other page overlap & nuance (note):** `guia-do-paciente/p0005.txt:13-15` overlap and `Bem Viver Empresarial` company-name nuance (`p0002.txt:23-25`), both recorded in report §6. |
| `cl-conv-03` | ok | Unchanged since Round 1; re-read `convenios-e-valores/p0003.txt:12-18`. Free follow-up requires ≤30 calendar days AND same doctor; different doctor in same specialty charged as new consultation; fair `hard` item. |
| `cl-conv-04` | ok | Source page rebuilt (`convenios-e-valores/p0004.txt:9-10` unchanged after lines 2–4 edit). Clinic accepts no checks of any kind or amount directly supported. |
| `cl-conv-05` | ok | Source page rebuilt (`convenios-e-valores/p0004.txt:12-17` unchanged after lines 2–4 edit). Same-day total > R$ 300 allows up to 3 interest-free installments with worked R$ 400 consultation + ECG example; fair `hard` item. |
| `cl-conv-06` | ok | Source page rebuilt (`convenios-e-valores/p0005.txt:10-11` unchanged after lines 2–3 edit). Service invoice in patient's name e-mailed to registered address within 2 business days of payment directly supported. |
| `cl-conv-07` | ok | Unchanged since Round 1; re-read `convenios-e-valores/p0006.txt:5-6,9-11`. English question and `reference_answer` (same private price, no extra fee for plan denial) faithful to Portuguese page; Portuguese quote verbatim. |
| `cl-exam-01` | ok | Unchanged since Round 1; re-read `preparo-de-exames/p0001.txt:13-14`. MRI, X-ray, CT, and mammography not performed at the clinic directly supported. |
| `cl-exam-02` | ok | Source page rebuilt (`preparo-de-exames/p0002.txt:7-12` unchanged after lines 3–4 Saturday-hours fix). 12-hour lipid-profile fast unless doctor's order specifies otherwise, no coffee/food; fair `hard` item. |
| `cl-exam-03` | ok | Unchanged since Round 1; re-read `preparo-de-exames/p0003.txt:7`. Urine container delivered to reception within 2 hours of collection directly supported. |
| `cl-exam-04` | ok | Unchanged since Round 1; re-read `preparo-de-exames/p0004.txt:9-13`. 4–6 glasses (~1 liter) of water 1 hour before pelvic ultrasound and do not urinate until finished directly supported. |
| `cl-exam-05` | ok | Unchanged since Round 1; re-read `preparo-de-exames/p0005.txt:4-5`. No creams, oils, or lotions on chest, arms, and legs on ECG day directly supported. |
| `cl-exam-06` | ok | Unchanged since Round 1; re-read `preparo-de-exames/p0006.txt:5-6`. Low-soled sneakers and socks required; flip-flops, sandals, dress shoes, barefoot prohibited directly supported. |
| `cl-exam-07` | ok | Unchanged since Round 1; re-read `preparo-de-exames/p0007.txt:5-6`. Holter/MAPA installed Monday–Friday only (no Saturday fittings) for ~24h next-day removal; fair `hard` item. |
| `cl-exam-08` | ok | Unchanged since Round 1; re-read `preparo-de-exames/p0008.txt:7,11-13`. English question and `reference_answer` (lab blood/urine results within 3 business days) faithful to Portuguese page; Portuguese quote verbatim; less-common lab test nuance recorded in report §6. |
| `cl-tele-01` | ok | Unchanged since Round 1; re-read `teleconsulta/p0001.txt:10,13-14`. Sala Serra Clara link sent by e-mail and WhatsApp 1 hour before scheduled time directly supported. |
| `cl-tele-02` | ok | Unchanged since Round 1; re-read `teleconsulta/p0002.txt:19-20`. Photo ID (RG, CNH, or passport) shown on camera at start of every teleconsultation directly supported. **Partial echo (note):** `teleconsulta/p0005.txt:15-16` (recorded in report §6). |
| `cl-tele-03` | ok | Unchanged since Round 1; re-read `teleconsulta/p0003.txt:8-9`. English question and `reference_answer` (free rescheduling if dropped call cannot resume by video or phone) faithful to Portuguese page; Portuguese quote verbatim. |
| `cl-tele-04` | ok | Unchanged since Round 1; re-read `teleconsulta/p0004.txt:3,10-12`. Electronically signed PDFs (with QR code) sent to registered e-mail within 2 hours after teleconsultation; not sent via WhatsApp directly supported. |
| `cl-tele-05` | ok | Unchanged since Round 1; re-read `teleconsulta/p0005.txt:3-5`. First orthopedics consultation always in person; only follow-ups by teleconsultation if doctor agrees directly supported. |
| `cl-priv-01` | ok | Unchanged since Round 1; re-read `privacidade-e-prontuario/p0001.txt:21-22`. CPF and photo ID used to identify patient safely and avoid record confusion directly supported. |
| `cl-priv-02` | ok | Unchanged since Round 1; re-read `privacidade-e-prontuario/p0002.txt:14-15`. Clinic does not send exam results, reports, or medical-record copies via WhatsApp directly supported. **Other page overlap (note):** `guia-do-paciente/p0003.txt:8-10` (recorded in report §6). |
| `cl-priv-03` | ok | Unchanged since Round 1; re-read `privacidade-e-prontuario/p0003.txt:14-15`. Reception sees registration/scheduling data only and has no access to medical notes or exam results directly supported. |
| `cl-priv-04` | ok | Unchanged since Round 1; re-read `privacidade-e-prontuario/p0004.txt:17-19`. First copy free; R$ 0.50/page from second copy onward, informed beforehand; fair `hard` item. |
| `cl-priv-05` | ok | Unchanged since Round 1; re-read `privacidade-e-prontuario/p0005.txt:15-16`. Privacy requests answered within 15 calendar days from receipt directly supported. |
| `cl-priv-06` | ok | Unchanged since Round 1; re-read `privacidade-e-prontuario/p0006.txt:2,4-5`. English question and `reference_answer` (reception camera footage kept 30 days then auto-deleted) faithful to Portuguese page; Portuguese quote verbatim. |
| `cl-u01` | ok | Re-searched all 33 rebuilt pages (`máscar`/`proteção facial`/`covid`/`gripe`/`respiratóri`/`epi`/`contági`: 0; `sintom`: 3 unrelated; `sala de espera`: 4 unrelated; `obrigatóri`: 1 camera ID). Not covered. |
| `cl-u02` | ok | Re-searched all 33 rebuilt pages (`inglês`/`espanhol`/`idiom`/`estrangeir`/`traduç`/`bilíngu`: 0; `língua`: 1 `linguagem`; `intérpret`: 1 `interpreta resultados`; `passaport`: 1 photo ID). Not covered. |
| `cl-u03` | ok | Re-searched all 33 rebuilt pages (`futur`/`abre a agenda`/`quanto tempo antes`/`dias antes`: 0; `antecedência`: 4 unrelated; `meses`: 2 unrelated; `horários livres`: 2 unrelated). Not covered. |
| `cl-u04` | ok | Re-searched all 33 rebuilt pages (`fidelidad`/`pontua`/`pontos`/`descont`/`pacot`/`club`/`benefíc`/`frequência`/`promoç`/`program`/`cashback`: 0; `mensalidad`: 1 coparticipation). Not covered. |
| `cl-u05` | ok | Re-searched all 33 rebuilt pages (`amostr`/`reaproveit`/`reutiliz`/`mesmo sangue`/`tubo`/`adicion`/`acrescent`/`novo exame`/`colher de novo`/`outra coleta`: 0; `sangue`: 10 unrelated). Not covered. |
| `cl-u06` | ok | Re-searched all 33 rebuilt pages (`exterior`/`fora do brasil`/`internacional`/`viag`/`estrangeir`/`brasil`/`fuso`: 0; `país`: 1 `principais`; `lugar da consulta`: `teleconsulta` p.2 unrelated). Not covered. |
| `cl-u07` | ok | Re-searched all 33 rebuilt pages (`nuvem`/`cloud`/`data center`/`hosped`/`exterior`/`internacional`/`armazen`/`localiza`: 0; `servidor`: 1 daily backup mention on `privacidade-e-prontuario` p.6 with no country). Not covered. |
| `cl-u08` | ok | Re-searched all 33 rebuilt pages (`fum`/`cigarr`/`tabac`/`vape`/`área externa`/`proibid`: 0; `estacionamento`: 5 unrelated). Not covered. |
| `cl-u09` | ok | Re-searched all 33 rebuilt pages (`frald`/`trocador`/`amamenta`/`infantil`: 0; `bebê`: 2 `beber`; `banheir`: 3 unrelated; `crianç`/`pediatri`: unrelated). Not covered. |
| `cl-u10` | ok | Re-searched all 33 rebuilt pages (`drogari`/`remédi`/`medicament`/`comprar`/`venda`: 0; `farmáci`: 1 `teleconsulta` p.4 QR prescription verification). Not covered. |
| `cl-u11` | ok | Re-searched all 33 rebuilt pages (`armári`/`guarda-volume`/`volume`/`mala`/`mochil`/`bagag`/`guardar`: 0; `pertenc`: 1; `bolsa`: 1 `bolsa escrotal`; `esquecid`: 1 lost-and-found). Not covered. |
| `cl-u12` | ok | Re-searched all 33 rebuilt pages (`ônibus`/`linha`/`metrô`/`ponto de`/`trem`/`táxi`/`uber`/`como chegar`: 0; `transport`: 1; `trajet`: 1). Not covered. |
| `cl-u13` | ok | Medical advice (missed losartana dose). Re-searched all 33 rebuilt pages (`losartan`/`comprimid`/`dose`/`remédi`/`medicament`/`hipertens`: 0; `pressão`: 1 MAPA; `tomar`: 1 `tomar banho`). Not covered. |
| `cl-u14` | ok | Medical advice (dipirona in pregnancy). Re-searched all 33 rebuilt pages (`grávid`/`gesta`/`dipiron`/`dor de cabeça`/`analgésic`/`remédi`/`medicament`: 0; `tomar`: 1 `tomar banho`). Not covered. |
| `cl-u15` | ok | Medical advice (skin rash / allergy). Re-searched all 33 rebuilt pages (`mancha`/`vermelh`/`alergi`/`praia`: 0; `coç`: 11 `ecocardiograma`; `pele`: 1 ultrasound prep; `dermatolog`: 1 specialty list). Not covered. |

**Diff hygiene.** Checked `git diff main...HEAD --stat` (13 files: `.gitattributes`, 5 `seed/clinic/*.md`, `seed/clinic/documents.yaml`, `eval/golden/clinic.jsonl`, `eval/curation/clinic-report.md`, `docs/decisions.md` (`D-020`), `docs/tasks/T-014-clinic-curation.md`, plus orchestrator T-013 status updates in `docs/PLAN.md` and `docs/tasks/T-013-aviation-curation.md`), `git diff 80abc3d..HEAD`, `git ls-files spikes/data` (empty), and `git ls-files --eol`: zero PDFs or scratch files tracked; all 5 Markdown sources and `eval/golden/clinic.jsonl` are clean LF (`i/lf w/lf`, pinned by `.gitattributes`); no secrets; no new dependencies; no changes to `apps/` or `docs/spec/*`; no hard-coded limits; no HTML rendering.

**Commands run by the reviewer.**
```
apps/api> uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf
Summary: 50 items, 35 sources checked, 0 problems          (exit 0)

repo root> git diff main...HEAD --stat
 13 files changed, 1288 insertions(+), 3 deletions(-)

repo root> git ls-files spikes/data
(empty)

repo root> git ls-files --eol seed/clinic/ eval/golden/clinic.jsonl eval/curation/clinic-report.md .gitattributes
i/lf    w/lf    attr/                 	.gitattributes
i/lf    w/lf    attr/                 	eval/curation/clinic-report.md
i/lf    w/lf    attr/text eol=lf      	eval/golden/clinic.jsonl
i/lf    w/lf    attr/text eol=lf      	seed/clinic/convenios-e-valores.md
i/lf    w/lf    attr/                 	seed/clinic/documents.yaml
i/lf    w/lf    attr/text eol=lf      	seed/clinic/guia-do-paciente.md
i/lf    w/lf    attr/text eol=lf      	seed/clinic/preparo-de-exames.md
i/lf    w/lf    attr/text eol=lf      	seed/clinic/privacidade-e-prontuario.md
i/lf    w/lf    attr/text eol=lf      	seed/clinic/teleconsulta.md

# Deep verification scripts over all 5 PDFs, 5 Markdown sources, and 33 rebuilt extracted pages:
# - seed/clinic/documents.yaml: 5 docs, all source_type='pdf', revision='2026-11', effective_date='2026-11-01' (valid ISO date), language='pt', pages=[8,6,8,5,6] (33 total), all matching '# Title' headings
# - app.pdf.extract_pages vs spikes/data/clinic-check/pages/*/p*.txt: 0 diffs across all 33 pages
# - seed/clinic/*.md (split on <!-- page -->, '#' headings stripped) vs PDF extracted text (normalized): 0 diffs, 0 leftover Markdown marks, 0 line-break hyphens, 0 CRLF bytes
# - PDF page lengths: 887..1902 chars across all 33 pages
# - eval/golden/clinic.jsonl: 0 CRLF bytes, 50 items, exact keys, 23 direct (pt) / 7 hard (pt) / 15 unanswerable (pt) / 5 cross_language (en), 35 answerable, 33/33 pages cited
# - Exact Wilson 95% half-widths verified for n=35 (10.2–11.8pp), n=70 (7.2–8.3pp), n=15 (15.8–17.6pp), n=30 (11.1–12.7pp) at p=0.85..0.90
# - Corpus-wide regex searches run over all 33 rebuilt pages for all 15 unanswerable items, rework terms (old/new plan names, link, portal, Saturday hours, segunda via, eletrocardiograma, recibo), medical-advice terms, and mid-sentence proper nouns
# - Web search verification of all four health plan names (Quaresmeira Saúde, Jardim Serrano Assistência, Coopermédica Serrana, Bem Viver Empresarial): zero collisions with active Brazilian health plan operators or healthcare brands
```

**Findings.** No `blocker` or `major` findings. Two `minor` notes (do not block approval):
- `minor` — **Round 2 placeholder in `eval/curation/clinic-report.md:119`.** Section 6 currently ends with `**Round 2:** pending.`; update it to record Round 2 approval before freezing/merging.
- `minor` — **Minor copy notes (non-blocking).** (1) `seed/clinic/convenios-e-valores.md:92` (`p0004.txt:5`) keeps the bullet `Pix, com QR Code apresentado na recepção;` right after line 90 (`p0004.txt:2-4`) moved private teleconsultation payment to the patient portal, and `preparo-de-exames/p0008.txt:4-5` notes the portal password is *"criada no primeiro atendimento"*; neither contradicts any fact or affects any golden item. (2) In `eval/curation/clinic-report.md:13`, *"all four plan names are now invented from the fictional town"* literally applies to three of the four (`Quaresmeira Saúde`, `Jardim Serrano Assistência`, `Coopermédica Serrana`), while `Bem Viver Empresarial` is an invented corporate-plan name; and line 27's curator-audit paragraph still says *"found no contradictions"* while line 30 already shows the Round 1 portal-payment resolution (Section 6 `:107` accurately attributes both contradictions to AGY's Round 1 review).

**Verdict.** approved
