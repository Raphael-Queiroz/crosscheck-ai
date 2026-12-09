import json

import pytest

from app.golden_check import main
from app.pdf import extract_pages
from app.text import normalize
from tests.pdf_fixtures import write_pdf

MANUAL_PAGES = [
    "Chapter 1. General\nThis manual covers routine inspection.",
    "Torque values\nTighten the bolt to 25 inch-pounds\nbefore installing the safety wire.",
    "Clínica Serra Clara\nO atendimento começa às 8h e termina às 18h.",
]


def item(item_id="q1", **overrides):
    base = {
        "id": item_id,
        "question": "What torque applies to the bolt?",
        "language": "en",
        "type": "direct",
        "answerable": True,
        "reference_answer": "25 inch-pounds.",
        "sources": [
            {
                "document_slug": "manual",
                "page": 2,
                "supporting_quote": "Tighten the bolt to 25 inch-pounds",
            }
        ],
    }
    base.update(overrides)
    return base


def unanswerable(item_id="u1"):
    return item(
        item_id,
        question="What is the warranty period?",
        type="unanswerable",
        answerable=False,
        reference_answer="The documents do not say.",
        sources=[],
    )


def source(page, quote, slug="manual"):
    return {"document_slug": slug, "page": page, "supporting_quote": quote}


@pytest.fixture
def corpus(tmp_path):
    pdf_dir = tmp_path / "pdfs"
    pdf_dir.mkdir()
    write_pdf(pdf_dir / "manual.pdf", MANUAL_PAGES)
    return pdf_dir


def run(tmp_path, corpus, items, capsys):
    golden = tmp_path / "golden.jsonl"
    lines = [line if isinstance(line, str) else json.dumps(line) for line in items]
    golden.write_text("\n".join(lines) + "\n", encoding="utf-8")
    code = main([str(golden), "--pdf-dir", str(corpus)])
    return code, capsys.readouterr().out


# --- Helpers shared with ingestion and citation checks ------------------------------------


def test_normalize_collapses_whitespace_and_case():
    assert normalize("  Tighten\n the\tBOLT  ") == "tighten the bolt"


def test_extract_pages_returns_one_text_per_page_in_file_order(corpus):
    pages = extract_pages(corpus / "manual.pdf")

    assert len(pages) == 3
    assert "routine inspection" in pages[0]
    assert "25 inch-pounds" in pages[1]
    assert "começa às 8h" in pages[2]


# --- R-EVL-02: the supporting quote exists on the stated page ----------------------------


def test_a_golden_set_whose_quotes_all_match_passes(tmp_path, corpus, capsys):
    code, out = run(tmp_path, corpus, [item("q1"), unanswerable("u1")], capsys)

    assert code == 0
    assert "q1" not in out


def test_a_quote_on_another_page_fails(tmp_path, corpus, capsys):
    bad = item("q7", sources=[source(1, "Tighten the bolt to 25 inch-pounds")])

    code, out = run(tmp_path, corpus, [bad], capsys)

    assert code == 1
    assert "q7" in out


def test_an_altered_quote_fails(tmp_path, corpus, capsys):
    bad = item("q8", sources=[source(2, "Tighten the bolt to 30 inch-pounds")])

    code, out = run(tmp_path, corpus, [bad], capsys)

    assert code == 1
    assert "q8" in out


def test_whitespace_line_breaks_and_case_do_not_matter(tmp_path, corpus, capsys):
    # The quote runs across a line break in the PDF and differs in case and spacing.
    ok = item(sources=[source(2, "TIGHTEN the bolt   to 25 inch-pounds before installing")])

    code, _ = run(tmp_path, corpus, [ok], capsys)

    assert code == 0


def test_a_portuguese_quote_matches(tmp_path, corpus, capsys):
    ok = item(language="pt", sources=[source(3, "O atendimento começa às 8h")])

    code, _ = run(tmp_path, corpus, [ok], capsys)

    assert code == 0


def test_a_page_past_the_end_of_the_document_fails(tmp_path, corpus, capsys):
    bad = item("q9", sources=[source(4, "Tighten the bolt")])

    code, out = run(tmp_path, corpus, [bad], capsys)

    assert code == 1
    assert "q9" in out


def test_a_document_without_a_pdf_fails(tmp_path, corpus, capsys):
    bad = item("q10", sources=[source(2, "Tighten the bolt", slug="missing-manual")])

    code, out = run(tmp_path, corpus, [bad], capsys)

    assert code == 1
    assert "q10" in out


def test_every_source_of_an_item_is_checked(tmp_path, corpus, capsys):
    two = item(
        "q11",
        type="hard",
        sources=[source(2, "Tighten the bolt"), source(1, "a quote that is nowhere")],
    )

    code, out = run(tmp_path, corpus, [two], capsys)

    assert code == 1
    assert "q11" in out


def test_every_failing_item_is_reported_not_only_the_first(tmp_path, corpus, capsys):
    items = [
        item("q12", sources=[source(1, "not here")]),
        item("q13"),
        item("q14", sources=[source(3, "not here either")]),
    ]

    code, out = run(tmp_path, corpus, items, capsys)

    assert code == 1
    assert "q12" in out
    assert "q14" in out
    assert "q13" not in out


# --- R-EVL-01: each item has the fields the evaluation needs ------------------------------


def without(key):
    broken = item("bad")
    del broken[key]
    return broken


@pytest.mark.parametrize(
    "broken",
    [
        without("question"),
        without("language"),
        without("type"),
        without("answerable"),
        without("reference_answer"),
        without("sources"),
        item("bad", type="easy"),
        item("bad", language="fr"),
        item("bad", answerable="yes"),
        item("bad", question=""),
        item("bad", reference_answer=" "),
        item("bad", sources=[]),
        item("bad", type="unanswerable", answerable=False),
        item("bad", type="direct", answerable=False, sources=[]),
        item("bad", sources=[source(0, "Tighten the bolt")]),
        item("bad", sources=[source(True, "Tighten the bolt")]),
        item("bad", sources=[source("2", "Tighten the bolt")]),
        item("bad", sources=[source(2, "")]),
        item("bad", sources=[{"document_slug": "manual", "page": 2}]),
    ],
    ids=[
        "no-question",
        "no-language",
        "no-type",
        "no-answerable",
        "no-reference-answer",
        "no-sources",
        "unknown-type",
        "unknown-language",
        "answerable-not-bool",
        "empty-question",
        "blank-reference-answer",
        "answerable-without-sources",
        "unanswerable-with-sources",
        "direct-but-not-answerable",
        "page-zero",
        "page-bool",
        "page-string",
        "empty-quote",
        "source-without-quote",
    ],
)
def test_a_malformed_item_fails_with_its_id(tmp_path, corpus, capsys, broken):
    code, out = run(tmp_path, corpus, [item("q1"), broken], capsys)

    assert code == 1
    assert "bad" in out


def test_an_item_without_an_id_is_reported_by_line(tmp_path, corpus, capsys):
    broken = item()
    del broken["id"]

    code, out = run(tmp_path, corpus, [item("q1"), broken], capsys)

    assert code == 1
    assert "line 2" in out


@pytest.mark.parametrize("line", ["{not json", "[1, 2]"])
def test_a_line_that_is_not_a_json_object_is_reported_by_line(tmp_path, corpus, capsys, line):
    code, out = run(tmp_path, corpus, [item("q1"), line], capsys)

    assert code == 1
    assert "line 2" in out


def test_duplicate_ids_fail(tmp_path, corpus, capsys):
    code, out = run(tmp_path, corpus, [item("dup"), item("dup")], capsys)

    assert code == 1
    assert "dup" in out


def test_blank_lines_are_ignored(tmp_path, corpus, capsys):
    code, _ = run(tmp_path, corpus, [item("q1"), "", unanswerable("u1"), ""], capsys)

    assert code == 0


def test_a_missing_golden_file_is_a_usage_error(tmp_path, corpus, capsys):
    code = main([str(tmp_path / "nope.jsonl"), "--pdf-dir", str(corpus)])

    assert code == 2


def test_a_missing_pdf_directory_is_a_usage_error(tmp_path, capsys):
    golden = tmp_path / "golden.jsonl"
    golden.write_text(json.dumps(item()) + "\n", encoding="utf-8")

    code = main([str(golden), "--pdf-dir", str(tmp_path / "no-such-dir")])

    assert code == 2
