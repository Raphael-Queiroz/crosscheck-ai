import json
from types import SimpleNamespace

import pytest

from app import golden_check
from app.pdf import extract_pages
from app.text import normalize
from tests.pdf_fixtures import write_pdf


def make_item(item_id="q1", **overrides):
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


def make_source(page, quote, slug="manual"):
    return {"document_slug": slug, "page": page, "supporting_quote": quote}


@pytest.fixture
def pdf_dir(tmp_path):
    directory = tmp_path / "pdfs"
    directory.mkdir()
    write_pdf(
        directory / "manual.pdf",
        [
            "Chapter 1. SECRET_PAGE_ONE_MARKER\nRoutine inspection overview.",
            "Torque values\nTighten the bolt to 25 inch-pounds\nbefore installing the safety wire.",
            "Clínica Serra Clara\nO atendimento começa às 8h e termina às 18h.",
        ],
    )
    return directory


def run_check(tmp_path, directory, lines, capsys):
    golden = tmp_path / "golden.jsonl"
    serialized = [line if isinstance(line, str) else json.dumps(line) for line in lines]
    golden.write_text("\n".join(serialized) + "\n", encoding="utf-8")
    code = golden_check.main([str(golden), "--pdf-dir", str(directory)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- normalize ---------------------------------------------------------------------------


def test_normalize_handles_empty_whitespace_and_casefold():
    assert normalize("") == ""
    assert normalize("   \t\r\n  ") == ""
    assert normalize("Straße\u00a0ÀS\t8H") == "strasse às 8h"


def test_normalize_does_not_apply_unicode_normalization_or_hyphen_repair():
    # R-ANS-02 specifies whitespace and casefold only.
    assert normalize("e\u0301") != normalize("\u00e9")
    assert normalize("turn-\nbuckle") == "turn- buckle"


# --- extract_pages -----------------------------------------------------------------------


def test_extract_pages_returns_empty_string_when_page_has_no_text(tmp_path, monkeypatch):
    class FakeReader:
        def __init__(self, _path):
            self.pages = [
                SimpleNamespace(extract_text=lambda: None),
                SimpleNamespace(extract_text=lambda: ""),
                SimpleNamespace(extract_text=lambda: "Page 3"),
            ]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr("app.pdf.PdfReader", FakeReader)
    assert extract_pages(tmp_path / "dummy.pdf") == ["", "", "Page 3"]


# --- golden_check branches and edge cases ------------------------------------------------


def test_each_pdf_is_extracted_once_per_run(tmp_path, pdf_dir, capsys, monkeypatch):
    calls = []
    real_extract = golden_check.extract_pages

    def counting_extract(path):
        calls.append(path)
        return real_extract(path)

    monkeypatch.setattr(golden_check, "extract_pages", counting_extract)

    items = [
        make_item("q1", sources=[make_source(1, "Routine inspection")]),
        make_item(
            "q2",
            type="hard",
            sources=[
                make_source(2, "25 inch-pounds"),
                make_source(3, "começa às 8h"),
            ],
        ),
    ]
    code, out, _ = run_check(tmp_path, pdf_dir, items, capsys)

    assert code == 0
    assert calls == [pdf_dir / "manual.pdf"]
    assert "2 items, 3 sources checked, 0 problems" in out


def test_blank_lines_are_counted_in_line_numbers(tmp_path, pdf_dir, capsys):
    code, out, _ = run_check(tmp_path, pdf_dir, [make_item("q1"), "", "   ", "{bad json"], capsys)

    assert code == 1
    assert "line 4:" in out


def test_cross_language_and_answerable_consistency(tmp_path, pdf_dir, capsys):
    valid_cross = make_item(
        "c1",
        language="en",
        type="cross_language",
        answerable=True,
        sources=[make_source(3, "O atendimento começa às 8h")],
    )
    bad_unanswerable = make_item("u_bad", type="unanswerable", answerable=True)
    bad_cross = make_item("c_bad", type="cross_language", answerable=False, sources=[])

    code, out, _ = run_check(tmp_path, pdf_dir, [valid_cross, bad_unanswerable, bad_cross], capsys)

    assert code == 1
    assert "c1" not in out
    assert "u_bad" in out
    assert "c_bad" in out


@pytest.mark.parametrize("bad_id", ["", "   ", 123, None, ["q1"]])
def test_invalid_ids_are_reported_by_line_number(tmp_path, pdf_dir, capsys, bad_id):
    code, out, _ = run_check(tmp_path, pdf_dir, [make_item(bad_id)], capsys)

    assert code == 1
    assert "line 1:" in out


@pytest.mark.parametrize(
    "overrides",
    [
        {"language": ["en"]},
        {"type": {"kind": "direct"}},
        {"sources": "manual"},
        {"sources": ["not-an-object"]},
        {"sources": [make_source(2, "Tighten the bolt", slug="")]},
        {"sources": [make_source(2, "Tighten the bolt", slug="   ")]},
        {"sources": [make_source(2, "Tighten the bolt", slug=123)]},
        {"sources": [make_source(-1, "Tighten the bolt")]},
        {"sources": [make_source(1.5, "Tighten the bolt")]},
        {"sources": [make_source(2, "   ")]},
    ],
)
def test_non_hashable_and_malformed_field_types_do_not_crash(tmp_path, pdf_dir, capsys, overrides):
    code, out, _ = run_check(tmp_path, pdf_dir, [make_item("bad", **overrides)], capsys)

    assert code == 1
    assert "bad:" in out


@pytest.mark.parametrize("bad_slug", ["../secret", "sub/manual", "sub\\manual", "..", ".", "C:doc"])
def test_path_traversal_slugs_are_rejected(tmp_path, pdf_dir, capsys, bad_slug):
    # Place a real PDF one directory above pdf_dir to verify traversal cannot match it.
    write_pdf(tmp_path / "secret.pdf", ["Tighten the bolt"])

    bad = make_item("trav", sources=[make_source(1, "Tighten the bolt", slug=bad_slug)])
    code, out, _ = run_check(tmp_path, pdf_dir, [bad], capsys)

    assert code == 1
    assert "trav:" in out


def test_corrupt_pdf_reports_every_citing_item_once_extracted(
    tmp_path, pdf_dir, capsys, monkeypatch
):
    (pdf_dir / "broken.pdf").write_bytes(b"not a real pdf")
    calls = []
    real_extract = golden_check.extract_pages

    def counting_extract(path):
        calls.append(path)
        return real_extract(path)

    monkeypatch.setattr(golden_check, "extract_pages", counting_extract)

    items = [
        make_item("b1", sources=[make_source(1, "anything", slug="broken")]),
        make_item("b2", sources=[make_source(1, "anything", slug="broken")]),
        make_item("ok1"),
    ]
    code, out, _ = run_check(tmp_path, pdf_dir, items, capsys)

    assert code == 1
    assert "b1:" in out
    assert "b2:" in out
    assert "ok1" not in out
    assert calls.count(pdf_dir / "broken.pdf") == 1


def test_output_prints_no_page_text_on_mismatch(tmp_path, pdf_dir, capsys):
    bad = make_item("q_miss", sources=[make_source(1, "does not exist")])
    code, out, _ = run_check(tmp_path, pdf_dir, [bad], capsys)

    assert code == 1
    assert "q_miss:" in out
    assert "SECRET_PAGE_ONE_MARKER" not in out


def test_empty_golden_file_passes_with_zero_counts(tmp_path, pdf_dir, capsys):
    golden = tmp_path / "empty.jsonl"
    golden.write_text("\n\n", encoding="utf-8")

    code = golden_check.main([str(golden), "--pdf-dir", str(pdf_dir)])
    out = capsys.readouterr().out

    assert code == 0
    assert "0 items, 0 sources checked, 0 problems" in out


def test_usage_errors_print_message_to_stderr(tmp_path, pdf_dir, capsys):
    code = golden_check.main([str(tmp_path / "missing.jsonl"), "--pdf-dir", str(pdf_dir)])
    assert code == 2
    assert capsys.readouterr().err.strip()

    # Golden path is a directory, not a file.
    code = golden_check.main([str(pdf_dir), "--pdf-dir", str(pdf_dir)])
    assert code == 2
    assert capsys.readouterr().err.strip()

    # PDF dir path is a file, not a directory.
    golden = tmp_path / "golden.jsonl"
    golden.write_text(json.dumps(make_item()) + "\n", encoding="utf-8")
    code = golden_check.main([str(golden), "--pdf-dir", str(golden)])
    assert code == 2
    assert capsys.readouterr().err.strip()

    # Invalid UTF-8 golden file.
    bad_utf8 = tmp_path / "bad_utf8.jsonl"
    bad_utf8.write_bytes(b"\xff\xfe\x00")
    code = golden_check.main([str(bad_utf8), "--pdf-dir", str(pdf_dir)])
    assert code == 2
    assert capsys.readouterr().err.strip()
