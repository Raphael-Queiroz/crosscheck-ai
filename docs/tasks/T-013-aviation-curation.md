# T-013 — Curation: aviation sources, manifest and golden set

- **Status:** done (PR #19, squash-merged)
- **Milestone:** M1
- **Critical:** no
- **Implementer:** Claude Code (master curator) with research and writer subagents, one per document
- **Reviewer:** AGY (independent review: a session that did not see the writing)
- **Branch:** `feat/T-013-aviation-curation`
- **Rework rounds:** 1

The owner set this flow for curation (it replaces the usual roles of `AGENTS.md` section 2 for T-013 and T-014): background AGY has no web access, so research and writing are done by Claude Code subagents; Claude Code chooses the corpus and the size and writes the report; AGY reviews independently. Nobody in curation uses answers from the system.

## Spec (writer)

**Goal.** The aviation showcase has a corpus of current official FAA publications, a manifest that pins each file, a golden set that passes the T-015 check, and a curation report that justifies the size with its margin of error.

**Requirements covered.**
- `R-EVL-01` — golden set with all fields; frozen at the end of M1.
- `R-EVL-02` — every answerable item passes `app.golden_check`.
- `R-ING-03` — the manifest records title, source type, URL, revision, date, SHA-256, page count and language.

**Read first.** PRD sections 9.1 and 9.2 (owner's planning file); `docs/spec/architecture.md` section 10; `D-005`, `D-012`, `D-016`; `docs/spikes/pdf-extraction.md`.

**Owner rules (2026-12-08 and 2026-12-09).**
- Only official FAA publications, 3 to 5 documents, about 1,500 pages in total. The corpus always uses the current revision. Downloads only from faa.gov.
- PDFs stay out of Git. The manifest records link, revision, date, pages and sha256.
- The T-003 extraction script is run again on the files in use, to confirm extractable text and to map blank, duplicate and image-only pages; writing avoids those pages.
- Size: the smallest set that covers every document and theme, keeps the PRD 9.2 type proportions and fits the evaluation capacity of 100 questions per day (`D-016`); 50 per showcase is the working hypothesis, closed in the report with the margin of error.
- Independent review by AGY: answer each item from the stated page only; for unanswerable items, search the whole corpus.

**What to deliver.**
1. `seed/manifest.yaml` — one entry per document.
2. `eval/golden/aviation.jsonl` — the golden set (architecture section 10 format).
3. `eval/curation/aviation-report.md` — corpus (what was kept, replaced or left out, and why), page map of pages to avoid, size and margin of error, type and document distribution, how each step was checked, independent review outcome.

**Verification.**
- From `apps/api`: `uv run python -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir <folder with the three PDFs named by slug>` exits 0.
- Each file's sha256 equals the manifest.
- AGY's review section has a verdict for every item.

**Out of scope.** The `seed` command (T-027), the clinic showcase (T-014), any system answer.

## Spec check (implementer, before any code)

No questions; the flow and the rules are the owner's.

## Handoff (implementer)

**What changed.**
- `seed/manifest.yaml` — the three current FAA files (slug, title, source type, URL, revision, date, language, pages, bytes, sha256).
- `eval/golden/aviation.jsonl` — 50 items: 23 `direct`, 7 `hard`, 15 `unanswerable`, 5 `cross_language` (Portuguese questions); 35 answerable. Sources: 15 on `faa-h-8083-30b` (one per chapter 1–14, plus a second page for a two-passage item), 13 on `ac-43-13-1b-chg1` (one per chapter 1–13), 9 on `ac-43-9d` (8 sections, plus a second page for a two-passage item).
- The curation report comes after this review, so it can state the review outcome.

**Verification output.**
```
apps/api> uv run python -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current
Summary: 50 items, 37 sources checked, 0 problems          (exit 0)
sha256 of spikes/data/faa-current/*.pdf = the three values in seed/manifest.yaml
```

**Deviations from the spec.** None.

**Rework round 1** (on the Review below):
- `av-439d-u2` replaced: unpaid repair bill, may the shop keep the aircraft and its records (searched all pages for lien, payment, paid, pay, bill, owe, possession, withhold: no hit on the topic).
- `seed/manifest.yaml`: AC 43-9D title is the full title; `source_type: pdf` for all three; handbook `effective_date: "2023-07-21"` (PDF creation date; the handbook prints only the year), with a comment.
- `av-4313-06` reference answer keeps `DER` as the page writes it; `av-439d-04` writes `SBs (service bulletins)` and lists handbook p.72 as an accepted alternative source (same rule, section 91.421); `av-30b-11` adds the second consequence on p.417.
- Coverage gap: `av-439d-06` now asks about FAA Form 8130-3 and aircraft return to service (AC 43-9D p.12), replacing the discrepancy-list item. Size and type counts unchanged.
- `eval/curation/aviation-report.md` added (section 6 states the review outcome).
- `apps/api> uv run python -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current` → `Summary: 50 items, 38 sources checked, 0 problems` (exit 0).

**Notes for the independent reviewer (AGY).** You did not see the writing; work only from these files.
- Golden set: `eval/golden/aviation.jsonl`. Corpus as text, one file per page, from the same extractor ingestion will use: `spikes/data/faa-current/pages/<document_slug>/pNNNN.txt` (page `N` = position in the PDF, 4 digits, from 1).
- For each **answerable** item: read only the stated page file(s). Can the question be answered from that page alone, and does the page support the `reference_answer` (not just the quote)? Is the question clear and fair for its `type`? For `cross_language`, is the Portuguese question and answer faithful to the English page?
- For each **unanswerable** item: search all three page folders with several keywords and synonyms. Does any page answer it, fully or in part? Name the page if so.
- Fill the Review section with one row per item: `id` | `ok` or `fix` | evidence (page read, or the searches run for unanswerable items) and, for `fix`, what is wrong. Then a short list of findings classified `blocker` / `major` / `minor` and a verdict. A `fix` on any item is at least `major`.

## Review (reviewer)

Round 2 goes at the end of this section, under a heading `Round 2`; keep round 1 as it is.

Round 1, on commit `c1051e6`.

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-01` | fail | Schema and field check passes for all 50 lines of `eval/golden/aviation.jsonl`: exact keys (`id`, `question`, `language`, `type`, `answerable`, `reference_answer`, `sources`), unique IDs, valid types/languages (`23 direct`, `7 hard`, `15 unanswerable`, `5 cross_language` in `pt`), 35 answerable items covering all 14 chapters of `faa-h-8083-30b`, all 13 chapters of `ac-43-13-1b-chg1`, and 8 sections of `ac-43-9d`, with no blank, image-only, or duplicate pages cited. Fails on item `av-439d-u2` (`eval/golden/aviation.jsonl:47`), which is marked `unanswerable` (`answerable: false`) despite being partially answered by `faa-h-8083-30b` p.72 (`Section 91.419—Transfer of Maintenance Records`), p.88, and `ac-43-9d` p.3 (see item table and `major` finding #1). Deliverable #3 (`eval/curation/aviation-report.md`) is not yet in the branch, deferred per Handoff until after this review. |
| `R-EVL-02` | pass | `app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current` exited `0` (`Summary: 50 items, 37 sources checked, 0 problems`), verified both via `uv run --offline --no-sync` and directly via `apps/api/.venv/Scripts/python.exe`. Verified `spikes/data/faa-current/pages/ac-43-9d/p*.txt` matches `app.pdf.extract_pages` with 0 diffs and all 37 `supporting_quote` strings match the corresponding extracted page files after `app.text.normalize`. |
| `R-ING-03` | fail | All three entries in `seed/manifest.yaml` use `https://www.faa.gov/...` URLs and match the local PDFs in `spikes/data/faa-current/` on `sha256`, `bytes`, `pages` (677, 756, 24; 1,457 total), and `language` (`en`). Fails on three manifest defects (see `major` finding #2): (1) `ac-43-9d` (`seed/manifest.yaml:29`) records `title: Maintenance Records` (the title of canceled `AC 43-9C`), omitting `and FAA Form 8130-3 Return to Service` from the actual cover (`ac-43-9d/p0001.txt:7-8`), feedback form (`p0024.txt:18`), and PDF `/Subject` metadata; (2) `source_type` values `faa_handbook` (`:8`) and `faa_advisory_circular` (`:19, :30`) violate `document.source_type text NOT NULL CHECK (source_type IN ('pdf'))` in `apps/api/app/migrations/0001_initial.sql:27` and `docs/spec/architecture.md:43`; (3) `effective_date: "2023"` (`:11`) is a year-only string incompatible with `document.effective_date date` in `0001_initial.sql:30`. |

### Item-by-item independent review (50 items)

Every answerable item (35) was checked strictly against its stated page file(s) under `spikes/data/faa-current/pages/<slug>/pNNNN.txt`. Every unanswerable item (15) was searched across all 1,457 page files of all three documents using multiple keywords, stems, and synonyms, with candidate pages read in full.

| id | verdict | evidence |
|---|---|---|
| `av-30b-01` | ok | Read `faa-h-8083-30b/p0023.txt:38-44`. Page states tire cage guards are always used when inflating tires on aircraft wheels, and explicitly states the exception ("Tire cages are not required when adjusting pressure in tires installed on an aircraft."). Clear, fair `hard` exception item; page fully supports `reference_answer`. |
| `av-30b-02` | ok | Read `faa-h-8083-30b/p0075.txt:34-38,65-78`. Page states ADs must be followed to remain in compliance and that an Emergency AD may be distributed by fax, letter, or other methods and is issued and effective only to the people who actually receive it ("actual notice"). Clear `direct` item; fully supported. |
| `av-30b-03` | ok | Read `faa-h-8083-30b/p0099.txt:42-47`. Page states "The decimal system probably originated from the fact that we have ten fingers (or digits)." Portuguese question and `reference_answer` are faithful to the English page; quote preserved in English. |
| `av-30b-04` | ok | Read `faa-h-8083-30b/p0126.txt:56-59`. Page states reverse left/right parts always show the left-hand part in the drawing and call for the right-hand part in the title block. Clear `direct` item; fully supported (quote preserves `pypdf`'s `left- hand` line-wrap hyphenation). |
| `av-30b-05` | ok | Read `faa-h-8083-30b/p0179.txt:24-28`. Page states Bernoulli's principle verbatim: static pressure decreases where velocity increases, provided no energy is added to nor taken away from the fluid. Clear `direct` item; fully supported. |
| `av-30b-06` | ok | Read `faa-h-8083-30b/p0223.txt:19-21` and `p0224.txt:60-62`. Page 223 gives standard weight 6.7 lb/gal for jet fuel; page 224 gives 7.5 lb/gal for oil computed in a filled reservoir when draining is impractical. Clear, fair two-passage `hard` item; fully supported. |
| `av-30b-07` | ok | Read `faa-h-8083-30b/p0319.txt:47-50`. Page states AN381 corrosion-resistant steel cotter pin is used where nonmagnetic material is required or corrosion resistance is desired. Clear `direct` item; fully supported. |
| `av-30b-08` | ok | Read `faa-h-8083-30b/p0333.txt:57-61`. Page states the most common example of fretting corrosion is the smoking rivet found on engine cowling and wing skins. Clear `direct` item; fully supported. |
| `av-30b-09` | ok | Read `faa-h-8083-30b/p0357.txt:24-27`. Page states aircraft flaring tools produce a 35° to 37° flare and an automotive-type 45° tool is never permissible. Clear `direct` item; fully supported. |
| `av-30b-10` | ok | Read `faa-h-8083-30b/p0394.txt:54-56`. Page states the main disadvantage of penetrant inspection is that the defect must be open to the surface so penetrant can get into it. Clear `direct` item; fully supported. |
| `av-30b-11` | ok | Read `faa-h-8083-30b/p0417.txt:17-20`. Page directly states not to use a screwdriver to check an electric circuit because an electric arc will burn the tip and make it ineffective (also adds in the next sentence that in some cases it may fuse the blade and create a short circuit; see `minor` finding). Clear `direct` item; `reference_answer` supported. |
| `av-30b-12` | ok | Read `faa-h-8083-30b/p0455.txt:44-51`. Page states Benjamin Franklin first advanced conventional current theory, reasoning current flowed from a positive source into a negative source. Clear `direct` item; fully supported. |
| `av-30b-13` | ok | Read `faa-h-8083-30b/p0618.txt:66-73`. Page states Part 147 graduation or documented evidence of minimum 18 months practical experience for either airframe or powerplant, and 30 months for both. Clear, fair conditional multi-part `hard` item; fully supported. |
| `av-30b-14` | ok | Read `faa-h-8083-30b/p0636.txt:62-70`. Page states Transport Canada identified the twelve human factors ("dirty dozen") due to a large number of maintenance-related aviation accidents and incidents in the late 1980s and early 1990s. Portuguese question and `reference_answer` are faithful; English quote preserved. |
| `av-30b-u1` | ok | Searched all 3 docs for `holdover`/`hold-over` (0), `glycol` (0), `freezing rain/precip/drizzle` (0), `anti-ic`/`de-ic` (13 pages: deicing boots, plastic warning `faa-h-8083-30b` p.348, isopropyl cleaning p.351, line colors p.363, checklists p.379/389, prop deicing `ac-43-13-1b-chg1` p.482/721), `Type I..IV` + fluid (0 relevant), `frost` (5 unrelated). No page covers anti-icing fluid holdover times. |
| `av-30b-u2` | ok | Searched all 3 docs for `EASA` (6 pages: German TCDS oversight `faa-h-8083-30b` p.385-386; EASA Part-145 dual release & PMA parts `ac-43-9d` p.16, 17, 21, 22), `Part-66`/`Part 66` (0), `licence` (0), `JAR`/`JAA` (0 aviation), `B1`/`B2` (10 geometry/wiring/relay hits). No page covers EASA Part-66 licence categories. |
| `av-30b-u3` | ok | Searched all 3 docs for `water-wash`/`water wash` (5 hits: acid burn wash, film wash, water-washable penetrant), `compressor wash/clean` (0), `turbine wash/clean` (0), `engine wash` (0), `gas path` (0), `fouling` (0), `compressor blade` (2 hits: FOD check p.36, titanium p.253), `turbine`/`jet engine` near `wash`/`clean`/`detergent` (0 relevant). No page covers turbine compressor water-washing. |
| `av-30b-u4` | ok | Searched all 3 docs for `121.377` (0), `121.\d+` (5 pages: 121.1105, 121.5 MHz, 121.367, 121.380), `Part 121` (18 pages; overview on `faa-h-8083-30b` p.60-61 covers only subparts J/L manual & aging aircraft), `duty time/limit/rest/free` (0), `consecutive hours` (0), `seven-day`/`7-day` (1 hit: 24/7 AOG desk p.643), `rest period` (1 hit: generic human-factors advice on `faa-h-8083-30b` p.632, no Part 121 rule or hours). No page covers Part 121 maintenance duty/rest limits. |
| `av-30b-u5` | ok | Searched all 3 docs for `FADEC` (0), `full authority digital` (0), `firmware` (0), `data load` (0), `EEC`/`ECU`/`electronic engine control` (1 glossary entry on `ac-43-13-1b-chg1` p.750), `software` (10 hits: CAD, scales, SHEL, LORAN status `ac-43-13-1b-chg1` p.711, glossary p.753). No page covers loading FADEC software. |
| `av-4313-01` | ok | Read `ac-43-13-1b-chg1/p0038.txt:58-61`. Page specifies pitch pockets are acceptable in the center portion of a beam if at least 14 inches apart in the same growth ring and at most 1-1/2" long by 1/8" wide by 1/8" deep (plus edge exclusions). Clear, fair `hard` multi-constraint item; fully supported. |
| `av-4313-02` | ok | Read `ac-43-13-1b-chg1/p0079.txt:7-9`. Page NOTE explicitly states recovering or repairing with any fabric and/or coating other than the original manufacturer's type is considered a major alteration. Clear `direct` item; fully supported. |
| `av-4313-03` | ok | Read `ac-43-13-1b-chg1/p0140.txt:3-9`. Page states never to use hot water or steam directly on the plastic to heat it for forming because it will likely cause the acrylic to become milky or cloudy. Portuguese question and `reference_answer` are faithful; quote in English. |
| `av-4313-04` | ok | Read `ac-43-13-1b-chg1/p0175.txt:7,21-23`. Page explicitly states 2017 rivets (<= 3/16") and 2024 rivets (<= 5/32") may be replaced with 2117 rivets for general repairs provided replacements are 1/32" greater in diameter. Clear, fair `hard` multi-condition item; fully supported. |
| `av-4313-05` | ok | Read `ac-43-13-1b-chg1/p0251.txt:17-18`. Page defines weld undercutting as a decrease in parent material thickness at the toe of the weld caused by welding at too high a temperature. Clear `direct` item; fully supported. |
| `av-4313-06` | ok | Read `ac-43-13-1b-chg1/p0330.txt:9-13`. Page states if manufacturer information and limits for corrosion damage are not available, a DER must be consulted before returning the aircraft or part to service. Portuguese question and `reference_answer` are faithful and quote is in English (note: `Designated Engineering Representative` is not expanded on p.330 itself; see `minor` finding). |
| `av-4313-07` | ok | Read `ac-43-13-1b-chg1/p0367.txt:29-31`. Page states fiber or nylon self-locking nuts are not installed where temperatures exceed 250 ºF, and at least one thread must show past the nut after tightening. Clear, fair two-part `hard` item; fully supported. |
| `av-4313-08` | ok | Read `ac-43-13-1b-chg1/p0470.txt:11-12`. Page states verbatim that the highest rate of internal muffler failures occurs between 500 and 750 hours of operating time. Clear `direct` item; fully supported. |
| `av-4313-09` | ok | Read `ac-43-13-1b-chg1/p0491.txt:17-21`. Page states that if the age of a rubber shock (bungee) cord on old aircraft landing gear is near 5 years or more, it is advisable to replace it with a new cord. Clear `direct` item; fully supported. |
| `av-4313-10` | ok | Read `ac-43-13-1b-chg1/p0554.txt:8-10`. Page states verbatim that all weights in excess of maximum zero fuel weight must consist of usable fuel. Clear `direct` item; fully supported. |
| `av-4313-11` | ok | Read `ac-43-13-1b-chg1/p0579.txt:38`. Page states verbatim that NiCad vented batteries have a 1.2-volt nominal cell voltage. Clear `direct` item; fully supported. |
| `av-4313-12` | ok | Read `ac-43-13-1b-chg1/p0707.txt:18-21`. Page states verbatim that proper bonding on the order of 0.003 ohms is very important to the performance of avionics equipment. Clear `direct` item; fully supported. |
| `av-4313-13` | ok | Read `ac-43-13-1b-chg1/p0732.txt:9-12`. Page states verbatim that if the mechanic answers "NO" to any of the 20 personal minimums checklist questions, the aircraft should not be returned to service. Clear `direct` item; fully supported. |
| `av-4313-u1` | ok | Searched all 3 docs for `3D print`/`3-D print` (0), `3D` (3 hits: IC pin, 3D imaging/holography), `additive manufactur` (0), `stereolith`/`FDM`/`SLS`/`rapid prototyp`/`printed plastic/bracket` (0), `filament` (fabric/filiform corrosion), `owner-produced` (3 hits: wood spars/ribs, Form 8130-3 scope). No page covers 3D-printed aircraft parts. |
| `av-4313-u2` | ok | Searched all 3 docs for `outflow`/`out-flow` (0), `cabin altitude` (0), `cabin pressur` (1 hit: ultrasonic leak testing application on `ac-43-13-1b-chg1` p.301), `pressuriz` + `valve`/`cabin`/`adjust`/`differ`/`limit` (`faa-h-8083-30b` p.172/174 only illustrate differential pressure gauge concept; p.391 ATA heading; `ac-43-13-1b-chg1` p.1 scopes AC to nonpressurized areas, p.448/537/541 are compression/oxygen cylinders). No page covers adjusting a cabin pressurization outflow valve. |
| `av-4313-u3` | ok | Searched all 3 docs for `wear pin` (0), `wear indicator` (0), `carbon brake`/`carbon-carbon` (0), `brake` (32 pages; `ac-43-13-1b-chg1` p.495 `9-7f` only gives generic advice to inspect brakes for wear/discolored disks and replace per manufacturer recommendations; `faa-h-8083-30b` p.440 checks brake disc warp). No page covers carbon brakes or wear pin replacement lengths. |
| `av-4313-u4` | ok | Searched all 3 docs for `sulfid`/`sulphid` (5 hits: polysulfide rubber, copper-sulfide rectifier, ingot sulfide inclusions, silver sulfide tarnish, molybdenum disulfide), `PT6`/`PT-6` (0), `hot section` (0), `hot corrosion` (0), `compressor turbine` (0), `turbine blade` (6 hits: torsion, casting, borescope mention `faa-h-8083-30b` p.394 & `ac-43-13-1b-chg1` p.257). No page covers PT6 hot-section inspection or turbine blade sulfidation. |
| `av-4313-u5` | ok | Searched all 3 docs for `wiper` (8 hits: hydraulic seal wipers `faa-h-8083-30b` p.277/279 & `ac-43-13-1b-chg1` p.522; potentiometer wiper `faa-h-8083-30b` p.468/469/613), `windshield`/`windscreen` (12 pages, incl. `ac-43-13-1b-chg1` p.149-151 on acrylic repair/cleaning/installation only), `rain repellent/removal` (0), `blade pressure` (0). No page covers windshield wiper arms or blade pressure. |
| `av-439d-01` | ok | Read `ac-43-9d/p0002.txt:22-25`. Page states insufficient or nonexistent aircraft records may render the Airworthiness Certificate invalid. Clear `direct` item; fully supported. |
| `av-439d-02` | ok | Read `ac-43-9d/p0003.txt:22-34` and `p0011.txt:21-26`. Page 3 states the 1-year rule and the 24-month (or until repeated/superseded) exception for 14 CFR §§ 91.411 and 91.413; page 11 names the three tests (altimeter system, transponder system, data correspondence test). Clear, fair two-passage `hard` item; fully supported. |
| `av-439d-03` | ok | Read `ac-43-9d/p0006.txt:31-35`. Page states pilots may use "PP," "CP," or "ATP" for Private, Commercial, or Airline Transport Pilot Certificate when approving preventive maintenance for return to service. Clear `direct` item; fully supported. |
| `av-439d-04` | ok | Read `ac-43-9d/p0007.txt:3-9`. Page lists the three required items in the signed statement for a rebuilt zero-time engine (date rebuilt, each AD change, each SB change when the SB specifically requests an entry). Clear `direct` item; fully supported (note: `SBs` is not expanded to "service bulletins" on p.7 itself; see `minor` finding). |
| `av-439d-05` | ok | Read `ac-43-9d/p0007.txt:18-28`. Page states that when a recording tachometer / time-measuring device fails and requires change, the time in service and instrument reading at the change must be entered or record continuity is lost. Clear `direct` item; fully supported. |
| `av-439d-06` | ok | Read `ac-43-9d/p0008.txt:39-40`. Page states verbatim that copies of discrepancy lists no longer need to be forwarded to the responsible Flight Standards District Office (FSDO). Clear `direct` item; fully supported. |
| `av-439d-07` | ok | Read `ac-43-9d/p0009.txt:5-12`. Page states that after researching other records if the record is still incomplete, the owner/operator may make a notarized statement in the new record describing the loss and establishing time in service based on the research and best estimate. Portuguese question and `reference_answer` are faithful; English quote preserved. |
| `av-439d-08` | ok | Read `ac-43-9d/p0009.txt:24-30`. Page states that modifying a commercial computerized system to meet 14 CFR § 91.417 is the owner/operator's responsibility and may not be delegated. Clear `direct` item; fully supported. |
| `av-439d-u1` | ok | Searched all 3 docs for `correction fluid`/`white-out`/`liquid paper` (0), `cross out`/`line out`/`strike through`/`single line` (0 relevant), `mistak`/`erroneous`/`incorrect entry` (17 hits, none on logbook error correction), `43.12`/`falsif`/`obliterat`/`eras` (`faa-h-8083-30b` p.66 & p.617 cover fraudulent/intentional falsification only; `ac-43-13-1b-chg1` p.530 is life-raft inspection dates), `reissue`/`administrative error` (`ac-43-9d` p.13-14 cover FAA Form 8130-3 reissuance only, not aircraft logbook entries), `ink` (`ac-43-9d` p.14 is Form 8130-3 permanent ink). No page covers crossing out or correcting mistaken aircraft logbook entries. |
| `av-439d-u2` | fix | Searched all 3 docs for `export` (4 pages: `faa-h-8083-30b` p.53, 89, 385 German Export C of A import, 393 special flight permit), `foreign` (57 hits, none on export record copies), `deregist` (0), `91.419` (`faa-h-8083-30b` p.72), `transfer` + `record`/`sale` (`faa-h-8083-30b` p.72, 73, 88; `ac-43-9d` p.3, 7, 10). **Partially answered in the corpus:** while no page addresses export to another country or keeping copies in the U.S., the first clause ("When a U.S.-registered aircraft is sold..., what must be done with its original maintenance records") is directly answered by `faa-h-8083-30b` p.72 (`Section 91.419—Transfer of Maintenance Records`: when an aircraft is sold, records are transferred with it, or the purchaser may elect to let the seller retain the actual records while remaining responsible to make them available to the FAA/NTSB), `faa-h-8083-30b` p.88 (`91.417(a)(2)/(b)(2)`), and `ac-43-9d` p.3 (`8.2`). A grounded assistant retrieving p.72 or p.3 can legitimately emit a verified partial answer and fail refusal scoring (`R-EVL-04`). Replace or narrow the question so no part of it is answered by `§ 91.419` / `§ 91.417(b)(2)`. |
| `av-439d-u3` | ok | Searched all 3 docs for `Part 107`/`107.\d+` (only CFR title listings on `faa-h-8083-30b` p.52, p.54, outdated p.77 list, and `65.107` on p.89), `unmanned` (2 title listings on p.54, p.77), `UAV`/`UAS`/`drone`/`RPAS`/`remotely piloted` (only `faa-h-8083-30b` p.218 weighing mention). No page covers Part 107 small unmanned aircraft maintenance recordkeeping. |
| `av-439d-u4` | ok | Searched all 3 docs for `retir` (3 hits: oxygen cylinder retirement `ac-43-13-1b-chg1` p.541-542; life-limited part retirement times `ac-43-9d` p.10), `scrap` (17 unrelated hits), `salvage` (2 unrelated), `dismantl`/`decommission`/`demolish`/`permanently retired` (0 aircraft retirement hits), `retain`/`91.417(b)` (`ac-43-9d` p.3, `faa-h-8083-30b` p.71-73, 88 cover active operation and transfer at sale only). No page covers how long maintenance records must be kept after an aircraft is permanently retired or scrapped. |
| `av-439d-u5` | ok | Searched all 3 docs for `remote` (14 hits: Part 135 remote-area helicopter preventive maintenance `faa-h-8083-30b` p.63, remote switches/borescopes), `phone`/`video` (14 hits: IA fixed-base contact `faa-h-8083-30b` p.620, shift turnover call p.637, borescope video p.394), `physically present`/`in person`/`time and place` (`ac-43-9d` p.22 `B.15` applies only to FAA Form 8130-3, which `23.1.4` excludes from aircraft return to service), `43.7`/`supervis` (`faa-h-8083-30b` p.63-65, 619-621). No page addresses remote approval for aircraft return to service by phone or video. |

**Diff hygiene.** Checked `git diff main...HEAD` (5 files: `seed/manifest.yaml`, `eval/golden/aviation.jsonl`, `docs/tasks/T-013-aviation-curation.md`, `docs/PLAN.md`, `docs/tasks/T-016-token-expiry.md`): no PDFs committed; no secrets; no new dependencies; no changes to `apps/`, `docs/spec/*`, or `docs/decisions.md`; no hard-coded limits; no HTML rendering. The status edits in `docs/tasks/T-016-token-expiry.md` (`approved` -> `done`) and the T-016 row of `docs/PLAN.md` come from orchestrator bookkeeping commit `2411a37`. Deliverable #3 (`eval/curation/aviation-report.md`) is not yet present (deferred per Handoff to after this review).

**Commands run by the reviewer.**
```
apps/api> $env:UV_CACHE_DIR="<scratch>/uv-cache"; uv run --offline --no-sync python -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current
Summary: 50 items, 37 sources checked, 0 problems          (exit 0, 53s)

apps/api> .\.venv\Scripts\python.exe -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current
Summary: 50 items, 37 sources checked, 0 problems          (exit 0, 52s)

repo root> Get-FileHash -Algorithm SHA256 spikes/data/faa-current/*.pdf
ac-43-13-1b-chg1.pdf : 5F6626B91A273434E89F1DF0B4E612C56165113278CB27942432F34732B9ADAA (29962967 bytes, 756 pages) -> matches manifest
ac-43-9d.pdf         : 9FE26941DDA2F5BD8781FF3C6E477F7DCB0EAB272DE09FA4A96302979A09AAE2 (659014 bytes, 24 pages)    -> matches manifest
faa-h-8083-30b.pdf   : 0A39C01BBC454E77A49813CF27E2EF291756FA7111D9308BC290CD0EB71616FD (92539602 bytes, 677 pages) -> matches manifest

# Structural & metadata probes:
# - Exact item keys across all 50 rows: {answerable, id, language, question, reference_answer, sources, type}
# - Distribution: 23 direct (en), 7 hard (en), 15 unanswerable (en), 5 cross_language (pt); 35 answerable, 37 sources
# - ac-43-9d pages/*.txt vs app.pdf.extract_pages: 0 diffs
# - PDF metadata /Subject of ac-43-9d.pdf: 'Maintenance Records and FAA Form 8130-3 Return to Service'
# - Corpus-wide regex searches run over all 1,457 pages for all 15 unanswerable items
```

**Findings.**
- `major` — **`av-439d-u2` (`eval/golden/aviation.jsonl:47`) is partially answered in the corpus (`R-EVL-01`).** The question asks what must be done with original maintenance records when a U.S.-registered aircraft is sold and exported to another country, and whether copies must be kept in the U.S. Although export-specific rules and U.S. copy retention are absent, `faa-h-8083-30b` p.72 (`Section 91.419—Transfer of Maintenance Records`), `faa-h-8083-30b` p.88 (`91.417(a)(2)/(b)(2)`), and `ac-43-9d` p.3 (`8.2`) directly answer what happens to original maintenance records when an aircraft is sold (transferred with the aircraft, or retained by the seller with purchaser's consent subject to FAA/NTSB access). Because any verified statement turns the outcome from refusal into `answered` (`R-ANS-03`/`R-ANS-04`, `R-EVL-04`), replace or rewrite `av-439d-u2` so no part of it is answered by any of the three documents.
- `major` — **`seed/manifest.yaml` has a wrong document title and two schema incompatibilities with `0001_initial.sql` / `architecture.md` §3 (`R-ING-03`).**
  1. `ac-43-9d` (`seed/manifest.yaml:29`) uses `title: Maintenance Records` (the title of canceled `AC 43-9C`, `ac-43-9d/p0002.txt:3`) instead of its actual title `Maintenance Records and FAA Form 8130-3 Return to Service` (`ac-43-9d/p0001.txt:7-8`, `p0024.txt:18`, PDF `/Subject`). Since `R-ANS-07` displays `document.title` in every citation, update the title to match `AC 43-9D`.
  2. `source_type` (`seed/manifest.yaml:8,19,30`) uses `faa_handbook` and `faa_advisory_circular`, whereas `docs/spec/architecture.md:43` and `apps/api/app/migrations/0001_initial.sql:27` enforce `source_type text NOT NULL CHECK (source_type IN ('pdf'))`. Align `source_type` to `pdf` (moving FAA publication kind to a separate key if desired) so T-027 (`seed`) can insert rows without violating the DB constraint, or log an owner-approved decision before T-027.
  3. `effective_date: "2023"` (`seed/manifest.yaml:11`) for `faa-h-8083-30b` is a year-only string, which Postgres rejects for `document.effective_date date` (`0001_initial.sql:30`). Use a valid ISO `YYYY-MM-DD` date (or explicitly document/decide how year-only publication dates map to `document.effective_date` in T-027).
- `minor` — **Acronym expansions in `reference_answer` not spelled out on the cited page (`av-4313-06`, `av-439d-04`).** `ac-43-13-1b-chg1/p0330.txt` writes `DER` (expanded on p.244, p.328, p.750) while `av-4313-06` writes `DER (Designated Engineering Representative)`; `ac-43-9d/p0007.txt` writes `SBs`/`SB` (expanded on p.4) while `av-439d-04` writes `service bulletins`/`bulletin`. Both pages support the core answer, so both items are `ok`; matching the cited page's wording (or keeping `SBs (service bulletins)`) avoids any strict-judge discrepancy when only the cited page is retrieved.
- `minor` — **Secondary consequence omitted on `av-30b-11` (`faa-h-8083-30b/p0417.txt:17-20`).** `reference_answer` states the primary reason ("An electric arc will burn the screwdriver tip and make it ineffective"), omitting the following sentence ("In some cases, an electric arc may fuse the blade to the unit being checked, creating a short circuit."). Item is `ok`; worth noting in case a model cites both sentences.
- `minor` — **Cross-document overlap and coverage notes for `eval/curation/aviation-report.md` and T-028/T-029:** `av-439d-04` (`ac-43-9d` p.7) has a closely parallel passage on `faa-h-8083-30b` p.72 (`Section 91.421—Rebuilt Engine Maintenance Records`), and `av-4313-06` (`ac-43-13-1b-chg1` p.330) has a narrower parallel on `faa-h-8083-30b` p.343 (relevant when evaluating `R-EVL-04` accepted-page citations); all 8 `ac-43-9d` answerable items draw from pp. 2–11 and none cover Section 23 / Appendix B (FAA Form 8130-3, pp. 12–23); and no item directly queries a table cell despite the T-003 spike note (`docs/spikes/pdf-extraction.md:510`).

**Verdict.** changes-requested

---

### Round 2

Round 2, on commit `e7b34a0`.

**Rework round 1 check.** Checked `git diff c1051e6..HEAD` across `eval/golden/aviation.jsonl` (5 items edited/replaced), `seed/manifest.yaml`, and `eval/curation/aviation-report.md` (added), then re-checked all 50 items and all 3 deliverables independently:
- `major` #1 (`av-439d-u2` partially answered by `§ 91.419`) — **resolved**: replaced with an unpaid-repair-bill / mechanic's-lien question (`eval/golden/aviation.jsonl:47`). Exhaustive independent search across all 1,457 pages of all three documents confirmed zero coverage (see item table).
- `major` #2 (`seed/manifest.yaml` title, `source_type`, `effective_date`) — **resolved**: `ac-43-9d` now carries its full cover/metadata title `Maintenance Records and FAA Form 8130-3 Return to Service` (`seed/manifest.yaml:29`); all three entries use `source_type: pdf` (`:8, :19, :30`), matching `document.source_type CHECK (source_type IN ('pdf'))` (`0001_initial.sql:27`, `architecture.md:43`); `faa-h-8083-30b` now uses `effective_date: "2023-07-21"` (`:11`, matching PDF `/CreationDate: D:20230721090350-05'00'`, with explanatory comment), and all three `effective_date` values parse via `datetime.date.fromisoformat` for `document.effective_date date` (`0001_initial.sql:30`).
- `minor` #1 (`av-4313-06`, `av-439d-04` acronym wording) — **resolved**: `av-4313-06` (`:25`) keeps `DER` as written on `ac-43-13-1b-chg1/p0330.txt:12`; `av-439d-04` (`:41`) writes `SBs (service bulletins)` and adds `faa-h-8083-30b` p.72 (`Section 91.421—Rebuilt Engine Maintenance Records`) as an accepted alternative source.
- `minor` #2 (`av-30b-11` second consequence) — **resolved**: `av-30b-11` (`:11`) now includes fusing the blade and creating a short circuit from `faa-h-8083-30b/p0417.txt:18-20`.
- Coverage gap (`ac-43-9d` Form 8130-3 section) — **resolved**: `av-439d-06` (`:43`) replaced the discrepancy-list item with FAA Form 8130-3 aircraft return to service (`ac-43-9d/p0012.txt:10`, `23.1.4`), keeping size (50) and type counts (23 / 7 / 15 / 5) unchanged.
- Deliverable #3 (`eval/curation/aviation-report.md`) — **added and audited**: covers corpus choices (kept, replaced from T-003, left out), page map of pages to avoid, 50-item justification with independently verified 95% Wilson half-widths (`n=35`: 10.2–11.8 pp, `n=70`: 7.2–8.3 pp, `n=15`: 15.8–17.6 pp, `n=30`: 11.1–12.7 pp at 85–90%) and `D-016` daily capacity, exact type/document/source distribution (35 answerable, 38 sources, 15 unanswerable), verification steps, accepted-source semantics, and Round 1 review outcome (`Round 2` marked `pending` awaiting this review).

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-01` | pass | Validated all 50 JSONL lines of `eval/golden/aviation.jsonl`: exact keys (`id`, `question`, `language`, `type`, `answerable`, `reference_answer`, `sources`), unique IDs, valid types and languages (`23 direct` en, `7 hard` en, `15 unanswerable` en, `5 cross_language` pt; 35 answerable, 38 sources), covering all 14 chapters of `faa-h-8083-30b`, all 13 chapters of `ac-43-13-1b-chg1`, and 8 sections of `ac-43-9d` (including Form 8130-3 on p.12), with zero citations in any avoided page or range (`eval/curation/aviation-report.md:30-40`). All 35 answerable items verified from their stated page files alone and all 15 unanswerable items verified absent across all 1,457 pages (50/50 `ok` below). `eval/curation/aviation-report.md` satisfies Deliverable #3. |
| `R-EVL-02` | pass | Ran `app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current` independently via both `uv run --offline --no-sync` (52s) and `apps/api/.venv/Scripts/python.exe` (53s): both exited `0` with `Summary: 50 items, 38 sources checked, 0 problems`. Verified all 1,457 `spikes/data/faa-current/pages/<slug>/pNNNN.txt` files against `app.pdf.extract_pages` on the three PDFs: 0 content diffs (only 1 bare `\r` vs `\n` on uncited `faa-h-8083-30b` p.404), and all 38 `supporting_quote` strings match after `app.text.normalize`. |
| `R-ING-03` | pass | Parsed `seed/manifest.yaml` with PyYAML: 3 official `https://www.faa.gov/...` publications (1,457 pages total, within the 3–5 document / ~1,500-page owner bounds, PDFs kept out of Git). Every entry records `slug`, full cover/metadata `title`, `source_type: pdf` (`0001_initial.sql:27`, `architecture.md:43`), `url`, `revision`, valid ISO `YYYY-MM-DD` `effective_date` (`0001_initial.sql:30`), `language` (`en`), `pages` (`677`, `756`, `24`), `bytes`, and `sha256`, all matching the local PDFs in `spikes/data/faa-current/` exactly. |

### Item-by-item independent review — Round 2 (50 items)

All 38 cited page files across all 35 answerable items were read directly from `spikes/data/faa-current/pages/<slug>/pNNNN.txt`, and all 15 unanswerable items were independently re-searched across all 1,457 pages.

| id | verdict | evidence |
|---|---|---|
| `av-30b-01` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0023.txt:38-44`. Tire cage rule and on-aircraft pressure-adjustment exception directly supported; fair `hard` item. |
| `av-30b-02` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0075.txt:65-71`. Emergency AD distribution and "actual notice" rule directly supported; clear `direct` item. |
| `av-30b-03` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0099.txt:42-47`. Portuguese question and `reference_answer` faithful to English page; English quote preserved. |
| `av-30b-04` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0126.txt:56-59`. Left-hand part drawn / right-hand part called for in title block directly supported. |
| `av-30b-05` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0179.txt:24-28`. Bernoulli's principle and energy-transfer proviso directly supported. |
| `av-30b-06` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0223.txt:19-21` and `p0224.txt:60-62`. Jet fuel 6.7 lb/gal and filled-reservoir oil 7.5 lb/gal directly supported; fair two-passage `hard` item. |
| `av-30b-07` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0319.txt:47-50`. AN381 corrosion-resistant steel cotter pin for nonmagnetic / corrosion-resistant locations directly supported. |
| `av-30b-08` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0333.txt:57-61`. Smoking rivet as most common example of fretting corrosion directly supported. |
| `av-30b-09` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0357.txt:24-27`. Aircraft 35°–37° vs prohibited automotive 45° flaring tool directly supported. |
| `av-30b-10` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0394.txt:54-56`. Main disadvantage (defect must be open to surface) directly supported. |
| `av-30b-11` | ok | **Updated in Round 1 rework.** Read `faa-h-8083-30b/p0417.txt:17-20`. Updated `reference_answer` now faithfully covers both sentences on p.417 (electric arc burning tip / making it ineffective, and in some cases fusing blade to unit and creating a short circuit); quote verified. |
| `av-30b-12` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0455.txt:44-51`. Benjamin Franklin and positive-to-negative conventional flow directly supported. |
| `av-30b-13` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0618.txt:66-73`. 18 months for one rating / 30 months for both ratings without Part 147 graduation directly supported; fair `hard` item. |
| `av-30b-14` | ok | Unchanged since Round 1; re-read `faa-h-8083-30b/p0636.txt:62-70`. Transport Canada "dirty dozen" Portuguese question and answer faithful to English page; English quote preserved. |
| `av-30b-u1` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`holdover\|hold-over`: 0, `glycol`: 0, `freezing (rain\|precip\|drizzle)`: 0, `type I..IV + fluid`: 3 hydraulic-fluid hits on `ac-43-13-1b-chg1` p.507). Not covered. |
| `av-30b-u2` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`part-66`: 0, `licence`: 0, `b1..b2`: 3 trapezoid formula hits, `easa`: 22 hits all on TCDS oversight and Form 8130-3 dual release / PMA parts). Not covered. |
| `av-30b-u3` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`compressor + wash/clean`: 0, `turbine + wash/clean`: 0, `gas path`: 0, `water-wash`: 7 hits all acid burns, radiographic film, penetrant). Not covered. |
| `av-30b-u4` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`121.377`: 0, `duty time/limit/period/free`: 0, `consecutive hours`: 0, `rest period`: 1 generic human-factors hit on `faa-h-8083-30b` p.632). Not covered. |
| `av-30b-u5` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`fadec`: 0, `full authority digital`: 0, `firmware`: 0, `data load`: 0, `software version`: 0). Not covered. |
| `av-4313-01` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0038.txt:58-61`. Pitch pocket limits (center portion, ≥14 in. apart in same growth ring, ≤1-1/2" × 1/8" × 1/8") directly supported; fair `hard` item. |
| `av-4313-02` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0079.txt:7-9`. Different fabric/coating as major alteration directly supported. |
| `av-4313-03` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0140.txt:7-8`. Portuguese question/answer on hot water or steam turning acrylic milky/cloudy faithful to English page; English quote preserved. |
| `av-4313-04` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0175.txt:21-23`. 2017 (≤3/16") and 2024 (≤5/32") replacement with 2117 (+1/32" diameter) directly supported; fair `hard` item. |
| `av-4313-05` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0251.txt:17-18`. Weld undercutting definition and cause (too high a temperature) directly supported. |
| `av-4313-06` | ok | **Updated in Round 1 rework.** Read `ac-43-13-1b-chg1/p0330.txt:12-13`. Portuguese question and updated `reference_answer` (keeping `DER` as written on p.330) are completely faithful to the English page; English quote preserved. |
| `av-4313-07` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0367.txt:29-31`. 250 ºF limit and ≥1 thread showing past fiber/nylon self-locking nut directly supported; fair `hard` item. |
| `av-4313-08` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0470.txt:11-12`. 500 to 750 hours peak internal muffler failure rate directly supported. |
| `av-4313-09` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0491.txt:17-21`. Near 5 years or more replacement guidance for bungee shock cord directly supported. |
| `av-4313-10` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0554.txt:8-10`. Weights in excess of maximum zero fuel weight must consist of usable fuel directly supported. |
| `av-4313-11` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0579.txt:38-39`. 1.2-volt nominal cell voltage for NiCad vented batteries directly supported. |
| `av-4313-12` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0707.txt:20-21`. Bonding on the order of 0.003 ohms for avionics equipment directly supported. |
| `av-4313-13` | ok | Unchanged since Round 1; re-read `ac-43-13-1b-chg1/p0732.txt:9-12`. Answering "NO" to any of the 20 personal minimums questions means aircraft should not be returned to service directly supported. |
| `av-4313-u1` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`3d print`: 0, `additive manufact`: 0, `rapid prototyp`: 0, `3d`: 3 unrelated IC/imaging hits). Not covered. |
| `av-4313-u2` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`outflow`: 0, `cabin altitude`: 0, `differential pressure + cabin`: 0, `cabin pressur`: 1 ultrasonic leak-testing mention on `ac-43-13-1b-chg1` p.301). Not covered. |
| `av-4313-u3` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`wear pin`: 0, `wear indicator`: 0, `carbon brake`: 0, `brake + pin/minimum/carbon`: 0). Not covered. |
| `av-4313-u4` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`pt6`: 0, `hot section`: 0, `compressor turbine`: 0, `sulfid/sulphid`: 9 unrelated rubber/rectifier/steel/lubricant hits). Not covered. |
| `av-4313-u5` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`blade pressure`: 0, `rain repel`: 0, `windshield + arm/blade/wiper`: 0, `wiper`: 11 unrelated seal/potentiometer hits). Not covered. |
| `av-439d-01` | ok | Unchanged since Round 1; re-read `ac-43-9d/p0002.txt:23-25`. Insufficient/nonexistent records may render Airworthiness Certificate invalid directly supported. |
| `av-439d-02` | ok | Unchanged since Round 1; re-read `ac-43-9d/p0003.txt:22-34` and `p0011.txt:24-26`. 24-month exception to 1-year rule and the three §§ 91.411/91.413 tests directly supported; fair two-passage `hard` item. |
| `av-439d-03` | ok | Unchanged since Round 1; re-read `ac-43-9d/p0006.txt:33-35`. "PP," "CP," or "ATP" pilot certificate abbreviations directly supported. |
| `av-439d-04` | ok | **Updated in Round 1 rework.** Read both `ac-43-9d/p0007.txt:3-9` and `faa-h-8083-30b/p0072.txt:23-32`. `ac-43-9d` p.7 directly supports all three items in `reference_answer` (including `SBs (service bulletins)` when the SB specifically requests an entry); `faa-h-8083-30b` p.72 states the same `§ 91.421` rebuilt-engine signed statement rule as an accepted alternative citation source (`R-EVL-04`). Both quotes verified. |
| `av-439d-05` | ok | Unchanged since Round 1; re-read `ac-43-9d/p0007.txt:26-28`. Entering time in service and instrument reading at device change to preserve continuity directly supported. |
| `av-439d-06` | ok | **Replaced in Round 1 rework.** Read `ac-43-9d/p0012.txt:8-10`. Paragraph `23.1.4` states verbatim "FAA Form 8130-3 is not to be used for aircraft return to service." Clear, fair `direct` item covering the Form 8130-3 half of `ac-43-9d`; quote verified (see `minor` note on Appendix B p.21 `B.12.3`). |
| `av-439d-07` | ok | Unchanged since Round 1; re-read `ac-43-9d/p0009.txt:5-12`. Portuguese question/answer on notarized statement for lost/destroyed records faithful to English page; English quote preserved. |
| `av-439d-08` | ok | Unchanged since Round 1; re-read `ac-43-9d/p0009.txt:24-30`. Owner/operator non-delegable responsibility for modifying commercial computerized systems directly supported. |
| `av-439d-u1` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`correction fluid/white-out/liquid paper`: 0, `cross out/line out/strike through/single line`: 1 drafting-line hit, `mistak* + entry/record/log`: 0, `43.12`: 2 intentional-falsification hits). Not covered. |
| `av-439d-u2` | ok | **Replaced in Round 1 rework.** Independently searched all 1,457 pages for `lien*` (0), `unpaid` (0), `payment*`/`pay for`/`nonpayment` (0), `paid` (3: "attention paid"), `pay` (15: "pay attention"), `paying` (0), `invoice*` (3: Form 8130-3 Block 5 on `ac-43-9d` p.19), `bill/bills/billed/billing` (14: Bill of Material, bill of sale, duck's bill, electric bill, vibration repair bills on `ac-43-13-1b-chg1` p.489), `owe*` (1), `debt*` (3: negative-number math example), `withhold*/withheld` (2: 14 CFR 191 security info), `possess*` (33: none on retaining aircraft/records), `disput*` (1: vibration bills p.489), `impound*` (0), `custody` (0), `seiz*` (10: fasteners/engines), `fee/fees` (4: FAA registration/replacement fees), `hold`+`aircraft|record|logbook` (2: hold-down nuts, weighing chocks), `refus*`+`return|release|give|record|aircraft` (0), `surrender*` (10: certificates), `repair shop*` (2), `repair station*`+`record` (3), `state law|civil law|lawsuit|court` (2). Zero pages cover unpaid repair bills, mechanic's liens, or keeping an aircraft or its maintenance records until paid. |
| `av-439d-u3` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`part 107`: 1 CFR title listing on `faa-h-8083-30b` p.54, `unmanned`: 4 title listings, `drone/uas/uav`: 2 weighing mentions on p.218). Not covered. |
| `av-439d-u4` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`retir* + aircraft|record`: 0, `permanently retir|scrap*|salvag*|dismantl*|decommission`: 20 unrelated scraper/tool/material/flowchart hits). Not covered. |
| `av-439d-u5` | ok | Unchanged since Round 1; re-searched all 1,457 pages (`remote* + approv|return|inspect|service`: 2 borescope visual-inspection hits, `phone|video + approv|return|service`: 2 unrelated oxygen-mask/glossary hits, `physically present|in person`: 3 hits, incl. IA fixed-base contact on `faa-h-8083-30b` p.620). Not covered. |

**Diff hygiene.** Checked `git diff --stat main...HEAD`, `git log main..HEAD --stat`, `git diff c1051e6..HEAD`, and `git ls-files spikes/data` (6 files changed on the branch: `seed/manifest.yaml`, `eval/golden/aviation.jsonl`, `eval/curation/aviation-report.md`, `docs/tasks/T-013-aviation-curation.md`, `docs/PLAN.md`, `docs/tasks/T-016-token-expiry.md`): zero PDFs or `spikes/data/*` files tracked; no secrets; no new dependencies; no changes to `apps/`, `docs/spec/*`, or `docs/decisions.md`; no hard-coded limits; no HTML rendering.

**Commands run by the reviewer.**
```
apps/api> .\.venv\Scripts\python.exe -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current
Summary: 50 items, 38 sources checked, 0 problems          (exit 0, 53s)

apps/api> $env:UV_CACHE_DIR="<scratch>/uv-cache"; uv run --offline --no-sync python -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir ../../spikes/data/faa-current
Summary: 50 items, 38 sources checked, 0 problems          (exit 0, 52s)

repo root> Get-FileHash -Algorithm SHA256 spikes/data/faa-current/*.pdf
ac-43-13-1b-chg1.pdf : 5F6626B91A273434E89F1DF0B4E612C56165113278CB27942432F34732B9ADAA (29962967 bytes, 756 pages) -> matches manifest
ac-43-9d.pdf         : 9FE26941DDA2F5BD8781FF3C6E477F7DCB0EAB272DE09FA4A96302979A09AAE2 (659014 bytes, 24 pages)    -> matches manifest
faa-h-8083-30b.pdf   : 0A39C01BBC454E77A49813CF27E2EF291756FA7111D9308BC290CD0EB71616FD (92539602 bytes, 677 pages) -> matches manifest

repo root> apps/api/.venv/Scripts/python.exe -c "import yaml, datetime; ..."
3 [('faa-h-8083-30b', 'pdf', '2023-07-21', datetime.date(2023, 7, 21), 677, 92539602, 'en'), ('ac-43-13-1b-chg1', 'pdf', '2001-09-27', datetime.date(2001, 9, 27), 756, 29962967, 'en'), ('ac-43-9d', 'pdf', '2025-09-22', datetime.date(2025, 9, 22), 24, 659014, 'en')]

# Deep verification script over all 3 PDFs and 1,457 extracted pages:
# - PDF metadata /CreationDate of faa-h-8083-30b.pdf: D:20230721090350-05'00'; /Subject of ac-43-9d.pdf: 'Maintenance Records and FAA Form 8130-3 Return to Service'
# - app.pdf.extract_pages vs spikes/data/faa-current/pages/*/p*.txt: 0 content diffs across all 1,457 pages (only 1 bare \r vs \n on uncited faa-h-8083-30b p.404)
# - Pages < 50 chars: faa-h-8083-30b [1 (0 chars, 1 img), 84 (42 chars, 1 img), 211 (4 chars '5-62', 0 imgs)]; ac-43-13-1b-chg1 []; ac-43-9d []; exact duplicate non-empty pages: none
# - Excluded-range violations in eval/golden/aviation.jsonl: []
# - Exact Wilson 95% half-widths verified for n=35, 70, 15, 30, 28, 12 at p=0.85..0.90
# - Corpus-wide regex searches run over all 1,457 pages for all 15 unanswerable items
```

**Findings.** No `blocker` or `major` findings. Four `minor` notes (do not block approval):
- `minor` — **Page 211 description in `eval/curation/aviation-report.md:32`.** The table lists `faa-h-8083-30b` pages with under 50 characters as `1 (cover), 84 and 211 (image only)`. Direct PDF XObject inspection shows p.1 and p.84 each contain 1 image, whereas p.211 has 0 images and only the 4-character printed page label `'5-62'` (an intentional blank verso page, like p.220 in 30A from `docs/spikes/pdf-extraction.md:23`). Page 211 is properly avoided either way.
- `minor` — **Table-note wording in `eval/curation/aviation-report.md:80`.** `av-4313-01` (pitch pockets in wood, `ac-43-13-1b-chg1` p.38) is described as `"one value from a table"`; on `p0038.txt:41,58-61`, pitch pockets sit in prose item `1.e` under `Notes for Table 1-1` rather than inside a grid cell of Table 1-1.
- `minor` — **Overlap notes for T-028/T-029 (`av-439d-06`, `av-439d-04`).** `ac-43-9d` p.21 (`B.12.3`, Appendix B EASA Part-145 dual release) also contains the sentence `"FAA Form 8130-3 cannot be used for an aircraft return to service record."` (narrower EASA CRS context than general rule `23.1.4` on p.12, though retrieval could surface p.21). Also on `av-439d-04`, accepted alternative `faa-h-8083-30b` p.72 omits the `"when the SB specifically requests an entry"` qualifier present on `ac-43-9d` p.7; worth keeping in mind for judge calibration in T-028/T-029.
- `minor` — **Round 2 placeholder in `eval/curation/aviation-report.md:102`.** Section 6 currently ends with `**Round 2:** pending.`; update it to record Round 2 approval before freezing/merging.

**Verdict.** approved
