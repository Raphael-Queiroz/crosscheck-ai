# PDF Extraction Spike — FAA Candidate Documents (T-003)

- **Date:** 2026-12-08
- **Requirements:** `R-ING-01`, `R-ING-02`
- **Decisions evaluated:** `D-005`, `D-006`
- **Environment:** Python 3.12.10, `pypdf==7.3.1`, `pdfplumber==0.11.11`
- **Reproduce:** `uv run spikes/pdf_extraction.py` (downloads missing PDFs to `spikes/data/`, prints the summary table, and writes full sample outputs to `spikes/data/samples/`)

Page numbers throughout this report are 1-based positions in the PDF file (`D-005`), not printed page labels.

## 1. Full-document `pypdf` numbers

Character counts are measured after `.strip()` (leading/trailing whitespace removed), because `pypdf` emits leading whitespace-only lines on most pages of the two older handbooks.

| Document | Pages | `pypdf` time (s) | Median chars/page | Max chars/page | Pages < 50 chars |
|---|---:|---:|---:|---:|---:|
| `faa-h-8083-30-amt-general.pdf` | 698 | 34.11 | 3357.0 | 9155 | 12 |
| `ac-43.13-1b-chg1.pdf` | 646 | 8.56 | 2508.5 | 7037 | 3 |
| `ac-43-9d.pdf` | 24 | 0.68 | 2893.0 | 3453 | 0 |

### Pages with fewer than 50 characters (1-based)

- **`faa-h-8083-30-amt-general.pdf` (12 pages):** `[4, 6, 8, 54, 89, 102, 132, 220, 336, 366, 632, 642]`. Eleven are intentional blank verso pages containing only the printed page number (`ii`, `iv`, `vi`, `1-30`, `2-48`, `3-30`, `5-62`, `7-82`, `8-30`, `12-176`, `13-10`); `p.89` is a full-page sample Type Certificate image (`Figure 2-16`, 42 chars). Zero scanned prose chapters.
- **`ac-43.13-1b-chg1.pdf` (3 pages):** `[504, 580, 591]`. Pages `504` and `580` are completely blank (0 chars, 0 images); `p.591` holds only the running header and footer (`Par 11-239 Page 11-101`, 42 chars).
- **`ac-43-9d.pdf` (0 pages):** every page has substantial extractable text (minimum 670 chars on `p.23`).

### Extraction speed (`pypdf` vs `pdfplumber`)

- `pypdf` averaged **48.9 ms/page** on `faa-h-8083-30-amt-general.pdf`, **13.3 ms/page** on `ac-43.13-1b-chg1.pdf`, and **28.3 ms/page** on `ac-43-9d.pdf`.
- `pdfplumber` took **73–665 ms/page** on the 8 sampled pages printed by `spikes/pdf_extraction.py` (see Section 2), with dense handbook pages taking 434–665 ms/page. A separate 40-page exploratory timing pass (matching `SBX_MAX_PAGES_PER_FILE = 40`) took **22.29 s** on `faa-h-8083-30-amt-general.pdf` (557 ms/page) and **10.23 s** on `ac-43.13-1b-chg1.pdf` (256 ms/page), already exceeding `SBX_PARSE_TIMEOUT_SECONDS = 20` on complex layouts, versus ~1–3 s for `pypdf`.

## 2. Sampled pages

Page constants live in `SAMPLE_PAGES` in `spikes/pdf_extraction.py`. Full outputs are saved in `spikes/data/samples/`.

| Document | Layout | File page | Printed label | `pypdf` chars | `pdfplumber` chars | `pdfplumber` time |
|---|---|---:|---|---:|---:|---:|
| `faa-h-8083-30-amt-general.pdf` | `table` | 58 | `2-4` | 4322 | 4211 | 665 ms |
| `faa-h-8083-30-amt-general.pdf` | `two_columns` | 406 | `10-16` | 5454 | 5359 | 434 ms |
| `faa-h-8083-30-amt-general.pdf` | `plain_prose` | 5 | `iii` | 2465 | 2441 | 80 ms |
| `ac-43.13-1b-chg1.pdf` | `table` | 577 | `11-89` | 2145 | 1950 | 408 ms |
| `ac-43.13-1b-chg1.pdf` | `two_columns` | 350 | `7-43` | 3432 | 3354 | 110 ms |
| `ac-43.13-1b-chg1.pdf` | `plain_prose` | 1 | Cover | 2593 | 2549 | 124 ms |
| `ac-43-9d.pdf` | `table` | 20 | `B-2` | 2697 | 2654 | 80 ms |
| `ac-43-9d.pdf` | `two_columns` | — | — | — | — | — |
| `ac-43-9d.pdf` | `plain_prose` | 3 | `3` | 3453 | 3409 | 73 ms |

Notes on page selection:
- **`ac-43-9d.pdf` has no two-column page.** All 24 pages use a single-column layout (`p.18` is a landscape blank compliance-record form; `p.20` has Table B-1).
- Body chapters in both `faa-h-8083-30-amt-general.pdf` and `ac-43.13-1b-chg1.pdf` are predominantly two-column, so their single-column plain-prose samples come from front matter (`p.5` Preface and `p.1` Cover/Purpose/Reference).

## 3. Side-by-side sample excerpts and defects

Excerpts below are verbatim slices (at most 25 lines per side) from `spikes/data/samples/`. Leading blank lines in `pypdf` are noted by line number rather than wasted on empty code lines.

### 3.1 `faa-h-8083-30-amt-general.pdf` — Table (p. 58, Figure 2-3 SFAR table + prose below)

**`pypdf`** (`lines 19–27`, `51–55`, `72–76`, `93–98`; lines 1–18 are blank spaces):

```text
Special Federal Aviation Regulations
    SFAR No Title Appears in 14 CFR 
Table of Contents 
Special Federal Aviation Regulation No. 23 
Fuel venting and exhaust emission requirements for turbine engine powered airplanes. 
Special Flight rules in the Vicinity of the Grand Canyon National Park, AZ 
Removal of this SFAR e˜ective 10/8/2004 - Prohibition Against Certain Flights Between the 
United States and Libya 
Special Operating Rules for Air Tour Operators in the State of Hawaii 
...
Part 25 
Part 23 
Part 11 
Part 91 
Part 91 
...
13 
23 
27-5 
50-2 
65-1 
...
Figure 2-3. Special Federal Aviation Regulations From 14 CFR. 
The remainder of this text focuses only on those regulations 
relative to airworthiness certification. There are 30 of these 
listed in Figure 2-4, and they are shown graphically in 
Figure 2-5. A significant benefit of this chart is the visual 
effect showing the interaction of the regulation with other 
```

**`pdfplumber`** (`lines 1–10`, `33–45`):

```text
Special Federal Aviation Regulations
SFAR No Title Appears in 14 CFR
13 Table of Contents Part 25
23 Special Federal Aviation Regulation No. 23 Part 23
27-5 Fuel venting and exhaust emission requirements for turbine engine powered airplanes. Part 11
50-2 Special Flight rules in the Vicinity of the Grand Canyon National Park, AZ Part 91
65-1 Removal of this SFAR e˜ective 10/8/2004 - Prohibition Against Certain Flights Between the Part 91
United States and Libya
71 Special Operating Rules for Air Tour Operators in the State of Hawaii Part 91
73 Robinson R-22/R-44 Special Training and Experience Requirements Part 61
...
Figure 2-3. Special Federal Aviation Regulations From 14 CFR.
The remainder of this text focuses only on those regulations Title 14 CFR Part 3—General Requirements
relative to airworthiness certification. There are 30 of these Definitions. The following terms have the stated meanings
listed in Figure 2-4, and they are shown graphically in when used in 14 CFR part 3, section 3.5, Statements about
Figure 2-5. A significant benefit of this chart is the visual products, parts, appliances and materials.
effect showing the interaction of the regulation with other
• Airworthy means the aircraft conforms to its type
regulations and the placement of the regulation relative to its
design and is in a condition for safe operation.
impact on airworthiness. It is fundamentally important that
the definition of the term “airworthy” be clearly understood. • Product means an aircraft, aircraft engine, or aircraft
propeller.
Only recently did the FAA actually define the term “airworthy” • Record means any writing, drawing, map, recording,
```

- **What `pypdf` got wrong:** 18 leading whitespace-only lines; **broken table rows** because the PDF stream stores this table column-by-column (all 21 titles first, then all 21 `Part` values, then all 21 SFAR numbers), breaking row-to-column mapping; garbled PDF ligatures (`e˜ective`, `Air Tra°c`). Two-column prose below the table stays cleanly separated.
- **What `pdfplumber` got wrong:** Keeps every SFAR table row aligned, but **merges the two-column prose below the table** across lines (`...only on those regulations Title 14 CFR Part 3—General Requirements`); inherits the exact same garbled ligatures (`e˜ective`, `Air Tra°c`).

### 3.2 `faa-h-8083-30-amt-general.pdf` — Two columns (p. 406, Special Inspections)

**`pypdf`** (`lines 43–62`; lines 1–42 are blank spaces):

```text
to the aircraft structure has occurred. The procedures 
outlined on the following pages are general in nature and 
are intended to acquaint the aviation mechanic with the areas 
to be inspected. As such, they are not all inclusive. When 
performing any of these special inspections, always follow 
the detailed procedures in the aircraft maintenance manual. 
In situations where the manual does not adequately address 
the situation, seek advice from other maintenance technicians 
who are highly experienced with them. The following 
paragraphs describe some typical types of special inspections. 
Hard or Overweight Landing Inspection 
The structural stress induced by a landing depends not only 
upon the gross weight at the time, but also upon the severity 
of impact. The hard landing inspection is for hard landings at 
or below the maximum design landing limits. An overweight 
landing inspection must be performed when an airplane lands at 
a weight above the maximum design landing weight. However, 
because of the difficulty in estimating vertical velocity at the 
time of contact, it is hard to judge whether or not a landing 
has been sufficiently severe to cause structural damage. For 
```

**`pdfplumber`** (`lines 1–20`):

```text
to the aircraft structure has occurred. The procedures buckling, wrinkles, and sheared attachments. Inspect for
outlined on the following pages are general in nature and buckling in the area around the nacelles and in the nacelle
are intended to acquaint the aviation mechanic with the areas skin, particularly at the wing leading edge. Check for fuel
to be inspected. As such, they are not all inclusive. When leaks. Any sizeable fuel leak is an indication that an area
performing any of these special inspections, always follow may have received overloads that have broken the sealant
the detailed procedures in the aircraft maintenance manual. and opened the seams.
In situations where the manual does not adequately address
the situation, seek advice from other maintenance technicians If the landing gear was lowered during a period of severe
who are highly experienced with them. The following turbulence, inspect the surrounding surfaces carefully
paragraphs describe some typical types of special inspections. for loose rivets, cracks, or buckling. The interior of the
wheel well may give further indications of excessive gust
Hard or Overweight Landing Inspection conditions. Inspect the top and bottom fuselage skin. An
The structural stress induced by a landing depends not only excessive bending moment may have left wrinkles of a
upon the gross weight at the time, but also upon the severity diagonal nature in these areas.
of impact. The hard landing inspection is for hard landings at
or below the maximum design landing limits. An overweight Inspect the surface of the empennage for wrinkles, buckling,
landing inspection must be performed when an airplane lands at or sheared attachments. Also, inspect the area of attachment
a weight above the maximum design landing weight. However, of the empennage to the fuselage. These inspections cover
because of the difficulty in estimating vertical velocity at the the critical areas. If excessive damage is noted in any of the
time of contact, it is hard to judge whether or not a landing areas mentioned, the inspection must be continued until all
```

- **What `pypdf` got wrong:** 42 leading whitespace-only lines and trailing spaces per line. Column order is completely intact (left column lines 43–90, right column lines 91–137). Note: on a small number of pages where the PDF's own content stream interleaves columns row-by-row (e.g., `p.393–394`), `pypdf` also merges columns — and `pdfplumber` fails identically on those pages.
- **What `pdfplumber` got wrong:** **Merged left and right columns on every line**, mixing unrelated paragraphs (Hard Landing Inspection with Severe Turbulence and Lightning Strike). This occurs across the entire two-column body of the handbook.

### 3.3 `faa-h-8083-30-amt-general.pdf` — Plain prose (p. 5, Preface)

**`pypdf`** (`lines 4–17`; lines 1–3 are blank spaces):

```text
Preface 
The Aviation Maintenance Technician Handbook–General (FAA-H-8083-30A) was developed as one of a series of three 
handbooks for persons preparing for mechanic certification with airframe or powerplant ratings, or both. It is intended that 
this handbook will provide basic information on principles, fundamentals, and technical procedures in the subject matter 
areas common to both the airframe and powerplant ratings. Emphasis in this volume is on theory and methods of application. 
The handbook is designed to aid students enrolled in a formal course of instruction preparing for FAA certification as a 
maintenance technician as well as for current technicians who wish to improve their knowledge. This volume contains 
information on mathematics, aircraft drawings, weight and balance, aircraft materials, processes and tools, physics, electricity, 
inspection, ground operations, and FAA regulations governing the certification and work of maintenance technicians. New to 
this volume is a section addressing how successful aviation maintenance technicians incorporate knowledge and awareness 
of ethics, professionalism and human factors in the field. 
Because there are so many different types of airframes and powerplants in use today, it is reasonable to expect that differences 
exist in the components and systems of each. To avoid undue repetition, the practice of using representative systems and 
units is implemented throughout the handbook. Subject matter treatment is from a generalized point of view, and should 
```

**`pdfplumber`** (`lines 1–14`):

```text
Preface
The Aviation Maintenance Technician Handbook–General (FAA-H-8083-30A) was developed as one of a series of three
handbooks for persons preparing for mechanic certification with airframe or powerplant ratings, or both. It is intended that
this handbook will provide basic information on principles, fundamentals, and technical procedures in the subject matter
areas common to both the airframe and powerplant ratings. Emphasis in this volume is on theory and methods of application.
The handbook is designed to aid students enrolled in a formal course of instruction preparing for FAA certification as a
maintenance technician as well as for current technicians who wish to improve their knowledge. This volume contains
information on mathematics, aircraft drawings, weight and balance, aircraft materials, processes and tools, physics, electricity,
inspection, ground operations, and FAA regulations governing the certification and work of maintenance technicians. New to
this volume is a section addressing how successful aviation maintenance technicians incorporate knowledge and awareness
of ethics, professionalism and human factors in the field.
Because there are so many different types of airframes and powerplants in use today, it is reasonable to expect that differences
exist in the components and systems of each. To avoid undue repetition, the practice of using representative systems and
units is implemented throughout the handbook. Subject matter treatment is from a generalized point of view, and should
```

- **What `pypdf` got wrong:** 3 leading blank lines and 1 trailing space per line (`2465` vs `2441` chars). No lost or altered text.
- **What `pdfplumber` got wrong:** Nothing; clean single-column extraction.

### 3.4 `ac-43.13-1b-chg1.pdf` — Table (p. 577, Tables 11-19 to 11-22)

**`pypdf`** (`lines 11–16`, `31–48`; lines 1–10 are blank spaces):

```text
9/27/01 AC 43.13-1B CHG 1 
TABLE 11-19. Selection table for thin-wall sleeves. 
Wire or Cable 
Diameter Range 
(inches) 
Min.           Max. 
...
0.035  0.080 
0.075  0.110 
0.100  0.150 
0.135  0.225 
22 
22 
21 
21 
1.75 
1.75 
1.75 
1.75 
0.020 
0.020 
0.021 
0.021 
0.093 
0.125 
```

**`pdfplumber`** (`lines 1–15`):

```text
9/27/01 AC 43.13-1B CHG 1
TABLE 11-19. Selection table for thin-wall sleeves.
Wire or Cable Markable Installed Installed Wall As-supplied
Diameter Range Length * Sleeve Thickness Inside
(inches) (inches) Length (nom) (max inches) Diameter
Min. Max. (inches) (min inches)
0.035 0.080 22 1.75 0.020 0.093
0.075 0.110 22 1.75 0.020 0.125
0.100 0.150 21 1.75 0.021 0.187
0.135 0.225 21 1.75 0.021 0.250
* Based on 12 characters per inch
TABLE 11-20. Selection table for high-temperature sleeves.
Wire or Cable Markable Installed Installed As-supplied
Diameter Range Length * Sleeve Wall Inside
(inches) Length Thickness Diameter (min
```

- **What `pypdf` got wrong:** 10 leading blank lines; **broken table rows** in Tables 11-19, 11-20, and 11-22 (each column's values are emitted vertically in sequence rather than row-by-row, though Table 11-21 on the same page stays row-ordered); **mid-word split and swapped line** on the bottom footnote (`lines 151–153`: `* The specified tool tension setti` / `for special applications.` / `ngs are for typical cable application...`); soft hyphen `U+00AD` after `MS3367`. (Other AC 43.13-1B tables stored row-by-row, such as Table 7-1 torque values on `p.321`, stay row-intact in `pypdf`.)
- **What `pdfplumber` got wrong:** Preserves every data row and reads the bottom footnote cleanly, but **interleaves multi-line column headers across columns** (`Wire or Cable Markable Installed Installed Wall As-supplied`); retains the same `U+00AD` soft hyphen after `MS3367`.

### 3.5 `ac-43.13-1b-chg1.pdf` — Two columns (p. 350, Section 10 Safety Methods for Turnbuckles)

**`pypdf`** (`lines 22–41`; lines 1–21 are blank spaces):

```text
9/8/98 AC 43.13-1B 
SECTION 10.  SAFETY METHODS FOR TURNBUCKLES
 
7-179. GENERAL.  Safety all turnbuckles 
with safety wire using either the double or sin-
gle-wrap method, or with any appropriately 
approved special safetying device complying 
with the requirements of FAA Technical Stan-
dard Order TSO-C21. The swaged and un-
swaged turnbuckle assemblies are covered by 
AN standard drawings.  Do not reuse safety 
wire. Adjust the turnbuckle to the correct ca-
ble tension so that no more than three cable 
threads are exposed on either side of the turn-
buckle barrel. 
7-180. DOUBLE-WRAP METHOD. Of 
the methods using safety wire for safetying 
turnbuckles, the method described here is pre-
ferred, although either of the other methods 
described is satisfactory.  The method of dou-
```

**`pdfplumber`** (`lines 1–20`):

```text
9/8/98 AC 43.13-1B
SECTION 10. SAFETY METHODS FOR TURNBUCKLES
7-179. GENERAL. Safety all turnbuckles d. Wrap the remaining length of safety
with safety wire using either the double or sin- wire at least four turns around the shank and
gle-wrap method, or with any appropriately cut it off. Repeat the procedure at the opposite
approved special safetying device complying end of the turnbuckle.
with the requirements of FAA Technical Stan-
dard Order TSO-C21. The swaged and un- e. When a swaged terminal is being
swaged turnbuckle assemblies are covered by safetied, pass the ends of both wires through
AN standard drawings. Do not reuse safety the hole provided in the terminal for this pur-
wire. Adjust the turnbuckle to the correct ca- pose and wrap both ends around the shank as
ble tension so that no more than three cable previously described. If the hole is not large
threads are exposed on either side of the turn- enough to allow passage of both wires, pass
buckle barrel. the wire through the hole and loop it over the
free end of the other wire, and then wrap both
7-180. DOUBLE-WRAP METHOD. Of ends around the shank as previously described.
the methods using safety wire for safetying Another satisfactory double-wrap method is
turnbuckles, the method described here is pre- similar to the previous method, except that the
ferred, although either of the other methods spiraling of the wires is omitted as shown in
described is satisfactory. The method of dou- figure 7-26(B).
```

- **What `pypdf` got wrong:** 21 leading blank lines and trailing spaces; preserves source end-of-line hyphens (`sin-\ngle-wrap`, `ca-\nble`, `turn-\nbuckle`). Reading order across both columns is completely intact (`7-179` → `7-180(a)–(c)` in left column, then `7-180(d)–(e)` → `7-181` in right column).
- **What `pdfplumber` got wrong:** **Merged both columns on every line** (`7-179. GENERAL. Safety all turnbuckles d. Wrap the remaining length of safety`), scrambling procedures across the entire page. Retains the same end-of-line hyphenation.

### 3.6 `ac-43.13-1b-chg1.pdf` — Plain prose (p. 1, Cover / Purpose / Reference)

**`pypdf`** (`lines 7–23`; lines 1–6 are blank spaces):

```text
Advisory
Circular
 TITLE 14 OF THE CODE OF FEDERAL REGULATIONS (14 CFR) GUIDANCE MATERIAL 
Subject: ACCEPTABLE METHODS, Date: 9/8/98 AC No: 43.13-1B 
TECHNIQUES, AND PRACTICES AIRCRAFT Initiated by: AFS-640 Change: 1 
INSPECTION AND REPAIR 
1. 	 PURPOSE.  This advisory circular (AC) contains methods, techniques, and practices acceptable to the 
Administrator for the inspection and repair of nonpressurized areas of civil aircraft, only when there are no 
manufacturer repair or maintenance instructions. This data generally pertains to minor repairs. The repairs 
identified in this AC may only be used as a basis for FAA approval for major repairs. The repair data may 
also be used as approved data, and the AC chapter, page, and paragraph listed in block 8 of FAA form 337 
when: 
a. 	 the user has determined that it is appropriate to the product being repaired; 
b. 	it is directly applicable to the repair being made; and 
c. 	 it is not contrary to manufacturer’s data. 
2. CANCELLATION.  The AC 43.13-1A dated 1988 is canceled. 
3. REFERENCE:  Title 14 of the Code of Federal Regulations part 43, section 43.13(a) states that each 
```

**`pdfplumber`** (`lines 1–17`):

```text
Advisory
Circular
TITLE 14 OF THE CODE OF FEDERAL REGULATIONS (14 CFR) GUIDANCE MATERIAL
Subject: ACCEPTABLE METHODS, Date: 9/8/98 AC No: 43.13-1B
TECHNIQUES, AND PRACTICESAIRCRAFT Initiated by: AFS-640 Change: 1
INSPECTION AND REPAIR
1. PURPOSE. This advisory circular (AC) contains methods, techniques, and practices acceptable to the
Administrator for the inspection and repair of nonpressurized areas of civil aircraft, only when there are no
manufacturer repair or maintenance instructions. This data generally pertains to minor repairs. The repairs
identified in this AC may only be used as a basis for FAA approval for major repairs. The repair data may
also be used as approved data, and the AC chapter, page, and paragraph listed in block 8 of FAA form 337
when:
a. the user has determined that it is appropriate to the product being repaired;
b. it is directly applicable to the repair being made; and
c. it is not contrary to manufacturer’s data.
2. CANCELLATION. The AC 43.13-1A dated 1988 is canceled.
3. REFERENCE: Title 14 of the Code of Federal Regulations part 43, section 43.13(a) states that each
```

- **What `pypdf` got wrong:** 6 leading blank lines, trailing spaces, literal tab characters (`1. \t PURPOSE.`), and Private Use Area bar glyphs (`\uf8e7`, ``) from the source font.
- **What `pdfplumber` got wrong:** Emits the same `\uf8e7` PUA glyphs and drops the space after them (`PRACTICESAIRCRAFT`). Body prose is clean in both.

### 3.7 `ac-43-9d.pdf` — Table (p. 20, Appendix B Table B-1 Block 11 Terms)

**`pypdf`** (`lines 10–30`):

```text
Table B-1. FAA Form 8130-3 for Approval for Return to Service Block 11 Terms 
Enter: For: 
“OVERHAULED” A process that ensures the product or article is in complete 
conformity with the applicable service tolerances specified in the type 
certificate (TC) holder’s or equipment manufacturer’s ICA, or in the 
data approved or accepted by the responsible authority. The product 
or article will be at least disassembled, cleaned, inspected, repaired as 
necessary, reassembled, and tested in accordance with the approved 
standards and technical data or current standards and technical data 
acceptable to the Administrator, which have been developed and 
documented by the holder of a TC, Supplemental Type Certificate 
(STC), or a material, part, process, or appliance approval under 
14 CFR part 21 (refer to 14 CFR §§ 21.50, 43.2, and 91.421). 
“REPAIRED” Repair of the defect(s) using an applicable standard. 
“INSPECTED” and/or 
“TESTED” 
Examination or measurement in accordance with an applicable 
standard (e.g., visual inspection, functional testing, or bench testing). 
“MODIFIED” Alteration of a product or article to conform to an applicable 
standard. 
Note: The applicable standard must be described in block 12. 
```

**`pdfplumber`** (`lines 9–27`):

```text
Table B-1. FAA Form 8130-3 for Approval for Return to Service Block 11 Terms
Enter: For:
“OVERHAULED” A process that ensures the product or article is in complete
conformity with the applicable service tolerances specified in the type
certificate (TC) holder’s or equipment manufacturer’s ICA, or in the
data approved or accepted by the responsible authority. The product
or article will be at least disassembled, cleaned, inspected, repaired as
necessary, reassembled, and tested in accordance with the approved
standards and technical data or current standards and technical data
acceptable to the Administrator, which have been developed and
documented by the holder of a TC, Supplemental Type Certificate
(STC), or a material, part, process, or appliance approval under
14 CFR part 21 (refer to 14 CFR §§ 21.50, 43.2, and 91.421).
“REPAIRED” Repair of the defect(s) using an applicable standard.
“INSPECTED” and/or Examination or measurement in accordance with an applicable
“TESTED” standard (e.g., visual inspection, functional testing, or bench testing).
“MODIFIED” Alteration of a product or article to conform to an applicable
standard.
Note: The applicable standard must be described in block 12.
```

- **What `pypdf` got wrong:** Places printed footer `B-2` at line 3 (after the running header) and leaves trailing spaces. Every table row — including the wrapped two-line cell `“INSPECTED” and/or` / `“TESTED”` — stays intact.
- **What `pdfplumber` got wrong:** **Interleaves the wrapped left cell into the right column's second line** (`“TESTED” standard (e.g., visual inspection...)`).

### 3.8 `ac-43-9d.pdf` — Plain prose (p. 3, Section 8 Maintenance Record Requirements)

**`pypdf`** (`lines 1–18`):

```text
9/22/25  AC 43-9D 
3 
8 MAINTENANCE RECORD REQUIREMENTS. 
8.1 Responsibilities. Title 14 CFR § 91.417 states that an aircraft owner/operator shall keep 
and maintain aircraft maintenance records. However, 14 CFR § 43.9 states that each 
person who maintains, performs preventive maintenance, rebuilds, or alters an aircraft, 
airframe, aircraft engine, propeller, appliance, or component part shall make an entry in 
the maintenance record of that equipment. Title 14 CFR § 43.11 states that the person 
approving or disapproving for return to service an aircraft, airframe, aircraft engine, 
propeller, appliance, or component part after any inspection performed in accordance 
with 14 CFR part 91, part 125, § 135.411(a)(1), or § 135.419 shall make an entry in the 
maintenance record of that equipment. The persons authorized to perform maintenance 
can be found in 14 CFR §§ 43.3 and 43.7. 
8.2 Maintenance Records That Are to Be Retained. Title 14 CFR § 91.405 requires each 
owner or operator to ensure that maintenance personnel make appropriate entries in the 
maintenance records to indicate that the aircraft has been approved for return to service. 
Title 14 CFR § 91.417(a) sets forth the content requirements and retention requirements 
for maintenance records. Maintenance records may be kept in any format that provides 
```

**`pdfplumber`** (`lines 1–17`):

```text
9/22/25 AC 43-9D
8 MAINTENANCE RECORD REQUIREMENTS.
8.1 Responsibilities. Title 14 CFR § 91.417 states that an aircraft owner/operator shall keep
and maintain aircraft maintenance records. However, 14 CFR § 43.9 states that each
person who maintains, performs preventive maintenance, rebuilds, or alters an aircraft,
airframe, aircraft engine, propeller, appliance, or component part shall make an entry in
the maintenance record of that equipment. Title 14 CFR § 43.11 states that the person
approving or disapproving for return to service an aircraft, airframe, aircraft engine,
propeller, appliance, or component part after any inspection performed in accordance
with 14 CFR part 91, part 125, § 135.411(a)(1), or § 135.419 shall make an entry in the
maintenance record of that equipment. The persons authorized to perform maintenance
can be found in 14 CFR §§ 43.3 and 43.7.
8.2 Maintenance Records That Are to Be Retained. Title 14 CFR § 91.405 requires each
owner or operator to ensure that maintenance personnel make appropriate entries in the
maintenance records to indicate that the aircraft has been approved for return to service.
Title 14 CFR § 91.417(a) sets forth the content requirements and retention requirements
for maintenance records. Maintenance records may be kept in any format that provides
```

- **What `pypdf` got wrong:** Places printed footer `3` at line 2 (stream order) and appends trailing spaces. Prose is otherwise clean and complete.
- **What `pdfplumber` got wrong:** Nothing; places `3` at the bottom (line 44) and strips trailing spaces.

## 4. Cross-document defect summary

| Issue | `pypdf` | `pdfplumber` (default) | Notes |
|---|---|---|---|
| **Two-column prose** (dominant in FAA-H-8083-30 and AC 43.13-1B) | Clean on almost all pages; fails only on rare stream-interleaved pages (e.g., FAA-H-8083-30 `p.393–394`) | **Merges columns on every two-column page** | `pdfplumber(..., use_text_flow=True)` restores stream order, matching `pypdf` output (including `pypdf`'s defects) at 4–10× the runtime |
| **Column-ordered tables** (FAA-H-8083-30 `p.58`; AC 43.13-1B `p.577`) | **Shreds rows into sequential columns** | Keeps rows aligned; interleaves multi-line headers and merges adjacent two-column prose | Row-ordered tables (AC 43.13-1B `p.321` Table 7-1; AC 43-9D `p.20` Table B-1) stay intact in `pypdf` |
| **Garbled glyphs & missing characters** | 64 pages of FAA-H-8083-30 (`e˜ective`, `Air Tra°c`, `speciÿed`, `˜⁄˛`); 15 single-glyph CFF Type1 `fontTools` warnings on AC 43.13-1B (e.g., `p.55`) | **Same** garbled glyphs on FAA-H-8083-30; same single-glyph loss (`\ufffd`) on AC 43.13-1B `p.55` | Originates in source PDF font `/ToUnicode` maps; switching libraries does not fix it |
| **Whitespace & control characters** | Leading blank lines on 642/698 pages of FAA-H-8083-30 and 524/646 of AC 43.13-1B; trailing spaces; tabs on AC 43.13-1B `p.1` | Clean whitespace; keeps source `U+00AD` soft hyphens (236 pages) and `\uf8e7` PUA bars (137 pages) on AC 43.13-1B | Both libraries keep `U+00AD` and `\uf8e7`; trivial to normalize during ingestion (`T-020`) |
| **Rasterized tables/figures** | Caption text only (e.g., AC 43.13-1B `p.250` Table 5-4; FAA-H-8083-30 `p.89`) | Same | OCR is out of Stage 1 |

## 5. Recommendation (D-006)

**Confirm D-006 as written: keep `pypdf` as the Stage 1 PDF extractor. No change to `docs/decisions.md` is proposed.**

Why not switch to `pdfplumber`:

1. **Two-column integrity matters far more than column-ordered tables across this corpus.** Over 1,300 of the 1,368 pages across the three FAA candidates are two-column handbooks. `pdfplumber`'s default `extract_text()` corrupts nearly every two-column page by merging left and right lines, which directly breaks chunk coherence and verbatim citation verification (`R-ANS-02`). `pypdf` preserves column order cleanly on almost every page.
2. **Stream-order mode in `pdfplumber` (`use_text_flow=True`) removes its only advantage.** Turning on `use_text_flow=True` fixes column merging only by reverting to PDF stream order, which reproduces the exact same broken table rows (`p.58`, `p.577`) and stream-interleaved column pages (`p.394`) as `pypdf` while remaining 4–10× slower.
3. **Latency risk for free-trial uploads (`R-SBX-06`).** At 256–557 ms/page on complex FAA documents, `pdfplumber` already breaches `SBX_PARSE_TIMEOUT_SECONDS = 20` within `SBX_MAX_PAGES_PER_FILE = 40` (22.3 s on 40 pages of FAA-H-8083-30), whereas `pypdf` finishes 40 pages in ~1–3 s.
4. **Source-PDF encoding defects affect both libraries equally.** Garbled ligatures on FAA-H-8083-30, single-glyph Type1 symbols on AC 43.13-1B, soft hyphens, PUA bars, and raster tables are identical in both libraries.

### Practical notes for `T-020` and `T-029`

- **Normalization in `T-020`:** Collapse blank/whitespace-only lines and trailing spaces emitted by `pypdf`, and strip `U+00AD` soft hyphens before chunking so `R-ANS-02` quote verification is not tripped by invisible characters.
- **`R-ING-01` empty-page handling:** Check extractable text at the document level (not by rejecting a whole multi-page PDF when an individual blank verso page has <50 chars; FAA-H-8083-30 has 12 and AC 43.13-1B has 3).
- **Table loss monitoring in `T-029`:** Because `pypdf` breaks column-ordered tables (`p.58`, `p.577`), include table-lookup items in the aviation golden set (`T-013`). Only if `T-029` shows real citation or answer loss on tables should we revisit D-006 (for example, targeted table extraction or `pypdf`'s `extraction_mode="layout"` on table-only pages).
- **Sandbox page-cap awareness:** TOC and Index pages in the FAA handbooks reach 9,155 and 7,037 chars, above `SBX_MAX_CHARS_PER_PAGE = 6000`. That limit applies only to sandbox trials (`R-SBX-02`), not showcase `seed`, so no limit change is needed.
