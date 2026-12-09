# Curation report: aviation showcase (T-013)

Curated on 2026-12-09 by Claude Code, the master curator, following the flow in PRD section 9.1. Research subagents found and checked the sources. One writer subagent per document wrote the items. `app.golden_check` (T-015) checked every quote, and AGY, which had not seen the writing, reviewed each item independently. No answer from the system was used. The golden set freezes at the end of M1 (`R-EVL-01`).

## 1. Corpus

| Slug | Document | Revision in use | Pages | Why it is in |
|---|---|---|---|---|
| `faa-h-8083-30b` | Aviation Maintenance Technician Handbook – General | FAA-H-8083-30B (2023) | 677 | The general handbook covers the broad themes: safety, regulations and forms, weight and balance, materials, corrosion, inspection, tools, electricity, mechanic privileges, human factors. |
| `ac-43-13-1b-chg1` | AC 43.13-1B, Acceptable Methods, Techniques, and Practices – Aircraft Inspection and Repair | Change 1, Editorial Update (file of 2024-05-13) | 756 | The reference for inspection and repair. It is full of numbers, limits and exceptions, which is the material for `hard` items. |
| `ac-43-9d` | AC 43-9D, Maintenance Records and FAA Form 8130-3 Return to Service | Editorial Update of 2026-04-30 (AC dated 2025-09-22) | 24 | Short and rule-dense. It covers record keeping and return to service, a theme that mechanics ask about often and that the other two documents do not treat in depth. |

Total: 1,457 pages, within the owner's limits of 3 to 5 documents and about 1,500 pages. `seed/manifest.yaml` records the URL, revision, date, page count, size and sha256 of each file. Each file was downloaded from faa.gov, and its hash was recomputed on the downloaded file. Every `source_type` is `pdf`, the only value the `document` table accepts. The handbook prints only its year (2023), so its `effective_date` is the PDF creation date, 2023-07-21. The manifest says this in a comment.

**Replaced.** The T-003 spike used older files. The current revision replaced each one, following the owner's rule that the corpus always uses the current revision:
- FAA-H-8083-30A was replaced by 30B. The FAA airman testing advisory of 2023-03-31 says 30B is a minor, editorial revision.
- AC 43.13-1B was replaced by the full document with Change 1, Editorial Update.
- The original AC 43-9D was replaced by its Editorial Update.

Every item was written against the new files. No page reference was carried over from the old ones. A revision 30C has been announced but is not published, so it is not used.

**Left out.**
- A fourth document, such as AC 20-62E (replacement parts), was considered. The corpus is already at 1,457 pages, close to the ceiling, and the three documents cover the main themes of a maintenance assistant, so it was not added.
- The other AMT handbooks (Airframe and Powerplant) each have more than 1,000 pages, which would break the ceiling.

## 2. Pages the items avoid

I ran the T-003 extraction script again on the three files in use (pypdf, the extractor that ingestion uses):

| Document | Extraction time | Pages with under 50 characters | Duplicate pages |
|---|---|---|---|
| `faa-h-8083-30b` | 34.8 s | 1 (cover, image only), 84 (image only), 211 (blank page with only its label "5-62") | none |
| `ac-43-13-1b-chg1` | 12.5 s | none | none (the old file repeated pages 58–66 at 67–75; the Editorial Update does not) |
| `ac-43-9d` | 0.7 s | none | none |

The writers were also told not to quote from the following pages:
- front matter and tables of contents (30B pages 1–21, AC 43.13 pages 1–35, AC 43-9D page 1);
- glossaries, indexes and appendices (30B pages 656–677, AC 43.13 pages 734–756);
- the AC 43-9D feedback form (page 24);
- running headers, figure labels, and tables whose extracted text is scrambled.

## 3. Size: 50 items

The criteria are the three from PRD section 9.1. The chosen size is the smallest that meets all three.

**Coverage.** There is one answerable item per chapter: 14 for the handbook, 13 for AC 43.13-1B, and 8 different sections of AC 43-9D, including its FAA Form 8130-3 part. That makes 35 answerable items, the minimum that touches every main theme once. Keeping the PRD 9.2 proportions (18 : 6 : 12 : 4 out of 40) around 35 answerable items gives 50 in total:

| Type | PRD 9.2 (of 40) | Aviation (of 50) |
|---|---|---|
| `direct` | 18 | 23 |
| `hard` | 6 | 7 |
| `unanswerable` | 12 | 15 |
| `cross_language` (question in Portuguese) | 4 | 5 |

**Margin of error.** The table shows Wilson 95% half-widths for a rate near 85–90%, counted over the items each metric applies to. "Both showcases" assumes the clinic also has 50 items (T-014).

| Metric | Items, aviation | Margin, aviation | Items, both showcases | Margin, both |
|---|---|---|---|---|
| Accuracy and citation (answerable) | 35 | ±10 to ±12 points | 70 | ±7 to ±8 |
| Correct refusal (unanswerable) | 15 | ±16 to ±18 | 30 | ±11 to ±13 |
| Response language (cross-language) | 5 | count only | 10 | count only |

The provisional 40 would give ±11.5 to ±13 on accuracy per showcase and ±18 to ±20 on refusal. The 50 brings the combined accuracy margin under ±10 and the combined refusal margin to about ±12. Going to 100 per showcase would narrow accuracy to about ±7. But it would use the whole day's evaluation capacity (next criterion) and would need many more refusal items than the corpus has natural topics for. The refusal margin is still wide, and the quality table will say so, as PRD 9.2 requires.

**Cost.** One evaluation round costs about 3 AI calls per item: the answer and two judges. 50 items is 150 calls. Evaluation is planned at 100 questions per day (`D-016`), so both showcases fit in one day, or one showcase can run twice a day during tuning.

## 4. Distribution

| Document | `direct` | `hard` | `cross_language` | Answerable | Sources (pages) |
|---|---|---|---|---|---|
| `faa-h-8083-30b` | 9 | 3 | 2 | 14 | 16 (one item quotes two pages; one page is an accepted alternative for an AC 43-9D item) |
| `ac-43-13-1b-chg1` | 8 | 3 | 2 | 13 | 13 |
| `ac-43-9d` | 6 | 1 | 1 | 8 | 9 (one item quotes two pages) |
| **Total** | **23** | **7** | **5** | **35** | **38** |

There are 15 `unanswerable` items, 5 written by each writer.
- They stay in the maintenance domain: holdover times, EASA licences, compressor washing, part 121 rest rules, FADEC software, 3D-printed parts, pressurization, carbon brakes, PT6 hot section, wipers, logbook corrections, unpaid repair bills, drones, retired aircraft, remote return to service.
- Each writer searched all three documents for every one of its unanswerable items.

The 7 `hard` items include two that need two passages from different pages, one exception (tire cages), one size limit from the notes to a table (pitch pockets in wood), and number limits (rivet substitution, self-locking nuts, mechanic experience).

## 5. Checks

- `app.golden_check` on the full file reports `Summary: 50 items, 38 sources checked, 0 problems` and exits with code 0. Each writer also ran it on its own file before handing it in.
- The sha256 of each file in `spikes/data/faa-current/` matches the manifest.
- The master curator read every item before the review.

**Sources: required or accepted.** A golden item's `sources` lists the pages a correct citation may use (PRD 9.2: "página(s) aceitas"). In a two-passage `hard` item, the answer needs both pages. In `av-439d-04`, handbook page 72 is an accepted alternative: it states the same rebuilt-engine rule as AC 43-9D page 7. The evaluation (T-028, T-029) must count a citation as correct when it falls on any listed page.

**Known overlaps not listed as sources.** Handbook page 343 says a DER "can be brought in" when the manufacturer's corrosion limits do not cover the damage. That is narrower than `av-4313-06`, which asks what must happen before return to service, so page 343 is not an accepted page. AC 43-9D page 21 (Appendix B, EASA dual release) also says Form 8130-3 cannot be an aircraft return-to-service record; it is narrower than the general rule on page 12 that `av-439d-06` cites. Handbook page 72, accepted for `av-439d-04`, omits the AC's qualifier "when the SB specifically requests an entry". The judges in T-028 and T-029 should allow for both.

## 6. Independent review

AGY reviewed every item from the page files alone, in a session that had not seen the writing (task file, Review section).

**Round 1: changes requested.** 49 items `ok`, 1 `fix`, plus manifest defects:
- `av-439d-u2` (export of records) was partly answered by handbook page 72 (section 91.419, transfer of records at sale) and AC 43-9D page 3. It was replaced by a question on unpaid repair bills. A search of all 1,457 pages for "lien", "payment", "paid", "pay", "bill", "owe", "possession" and "withhold" found nothing on the topic.
- Manifest: the AC 43-9D title now reads "Maintenance Records and FAA Form 8130-3 Return to Service"; `source_type` is `pdf`; the handbook date is a full date.
- Minor: `av-4313-06` and `av-439d-04` now use the acronyms as their pages write them. `av-30b-11` adds the second consequence the page states. Handbook page 72 was added as an accepted page for `av-439d-04`.
- Coverage: no item covered the FAA Form 8130-3 half of AC 43-9D (pages 12–23). `av-439d-06` (discrepancy lists) was replaced by a Form 8130-3 item (page 12), keeping the size and the type counts.

**Round 2: approved.** AGY re-read every item and the rework, and found no blocker or major. Its four minor notes were wording in this report (pages 1, 84 and 211; the pitch-pocket source; the two overlaps above; this line), now fixed.
