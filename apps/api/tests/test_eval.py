"""T-028 acceptance: evaluation scoring, summary and table (R-EVL-04..07, R-LNG-01)."""

import pytest
from pydantic import ValidationError

from app.eval import EvalSettings, render_markdown, score_item, summarize, wilson_interval
from app.providers import Slot

TITLES = {"ac-43-9d": "AC 43-9D", "faa-h-8083-30b": "Aviation Maintenance Technician Handbook"}

ANSWERABLE = {
    "id": "av-01",
    "question": "When does a mechanic have to make an entry in the maintenance record?",
    "language": "en",
    "type": "direct",
    "answerable": True,
    "reference_answer": "After maintenance, preventive maintenance, rebuilding or alteration.",
    "sources": [
        {"document_slug": "ac-43-9d", "page": 4, "supporting_quote": "shall make an entry"},
        {
            "document_slug": "faa-h-8083-30b",
            "page": 23,
            "supporting_quote": "make an entry in the maintenance record",
        },
    ],
}
UNANSWERABLE = {
    "id": "av-02",
    "question": "What is the price of a new tire for a Cessna 172?",
    "language": "en",
    "type": "unanswerable",
    "answerable": False,
    "reference_answer": "Not in the documents.",
    "sources": [],
}
JUDGES = ("judge-groq", "judge-gemini")


def source(title: str, page: int, quote: str) -> dict:
    return {"title": title, "page": page, "quote": quote}


def result(outcome="answered", language="en", sources=(), dropped=0, verdicts=(True, True)):
    return {
        "outcome": outcome,
        "language": language,
        "sources": list(sources),
        "dropped_citations": dropped,
        "verdicts": dict(zip(JUDGES, verdicts, strict=True)) if verdicts else {},
    }


def slot(name: str, base_url: str, paid: bool) -> Slot:
    return Slot(
        name=name,
        base_url=base_url,
        model="m",
        api_key_env="K",
        paid=paid,
        price_in=0,
        price_out=0,
        max_output_tokens=300,
    )


# --- R-EVL-06: Wilson interval ----------------------------------------------------------------


def test_wilson_interval_matches_known_values():
    low, high = wilson_interval(8, 10)
    assert low == pytest.approx(0.4902, abs=1e-4)
    assert high == pytest.approx(0.9433, abs=1e-4)
    low, high = wilson_interval(0, 5)
    assert low == pytest.approx(0.0, abs=1e-9)
    assert high == pytest.approx(0.4345, abs=1e-4)
    assert wilson_interval(0, 0) is None


# --- R-EVL-05: two judges from different providers --------------------------------------------


def test_judge_slots_must_be_two_from_different_providers():
    groq = slot("judge-groq", "https://api.groq.com/openai/v1", paid=False)
    gemini = slot("judge-gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", True)
    other_groq = slot("judge-groq-2", "https://api.groq.com/openai/v1", paid=False)

    settings = EvalSettings(judge_slots=[groq, gemini])
    assert [s.name for s in settings.judge_slots] == ["judge-groq", "judge-gemini"]
    with pytest.raises(ValidationError):
        EvalSettings(judge_slots=[groq])
    with pytest.raises(ValidationError):
        EvalSettings(judge_slots=[groq, other_groq])


# --- R-EVL-04: metrics per item ---------------------------------------------------------------


def test_a_citation_on_any_listed_page_is_correct():
    cited = [
        source("AC 43-9D", 9, "an unrelated passage"),
        source("Aviation Maintenance Technician Handbook", 23, "make an entry"),
    ]
    scored = score_item(ANSWERABLE, result(sources=cited), TITLES)
    assert scored["citation_correct"] is True
    assert scored["language_correct"] is True
    assert scored["answer_correct"] is True
    assert scored["undue_refusal"] is False
    assert scored["correct_refusal"] is None
    assert scored["error"] is False


def test_a_citation_off_the_listed_pages_is_not():
    # Right page number in the wrong document, and the right document on the wrong page.
    cited = [
        source("AC 43-9D", 23, "make an entry"),
        source("Aviation Maintenance Technician Handbook", 4, "make an entry"),
    ]
    scored = score_item(ANSWERABLE, result(sources=cited), TITLES)
    assert scored["citation_correct"] is False


def test_answer_correct_needs_both_judges_and_a_disagreement_is_flagged():
    cited = [source("AC 43-9D", 4, "shall make an entry")]
    agreed = score_item(ANSWERABLE, result(sources=cited, verdicts=(True, True)), TITLES)
    split = score_item(ANSWERABLE, result(sources=cited, verdicts=(True, False)), TITLES)
    rejected = score_item(ANSWERABLE, result(sources=cited, verdicts=(False, False)), TITLES)

    assert (agreed["answer_correct"], agreed["judges_disagree"]) == (True, False)
    assert (split["answer_correct"], split["judges_disagree"]) == (False, True)
    assert (rejected["answer_correct"], rejected["judges_disagree"]) == (False, False)


def test_an_unavailable_judge_makes_the_answer_not_correct():
    cited = [source("AC 43-9D", 4, "shall make an entry")]
    scored = score_item(ANSWERABLE, result(sources=cited, verdicts=(True, None)), TITLES)
    assert scored["answer_correct"] is False
    assert scored["judge_unavailable"] is True
    assert scored["judges_disagree"] is False


def test_refusals_score_as_correct_or_undue_refusal():
    undue = score_item(ANSWERABLE, result("refused_no_evidence", verdicts=()), TITLES)
    assert undue["undue_refusal"] is True
    assert undue["answer_correct"] is False
    assert undue["citation_correct"] is None
    assert undue["language_correct"] is None
    assert undue["correct_refusal"] is None
    assert undue["judge_unavailable"] is False

    for outcome in ("refused_no_evidence", "refused_unverified"):
        right = score_item(UNANSWERABLE, result(outcome, verdicts=()), TITLES)
        assert right["correct_refusal"] is True
        assert right["undue_refusal"] is None
        assert right["answer_correct"] is None

    cited = [source("AC 43-9D", 4, "shall make an entry")]
    wrong = score_item(UNANSWERABLE, result(sources=cited, verdicts=()), TITLES)
    assert wrong["correct_refusal"] is False
    assert wrong["citation_correct"] is None
    assert wrong["language_correct"] is True


def test_answer_in_another_language_is_not_language_correct():
    cited = [source("AC 43-9D", 4, "shall make an entry")]
    scored = score_item(ANSWERABLE, result("partially_verified", "pt", cited), TITLES)
    assert scored["language_correct"] is False


def test_errors_apply_to_no_metric():
    metrics = ("correct_refusal", "undue_refusal", "citation_correct", "language_correct")
    for item in (ANSWERABLE, UNANSWERABLE):
        for outcome in ("error", "limit_reached"):
            scored = score_item(item, result(outcome, None, verdicts=()), TITLES)
            assert scored["error"] is True
            assert all(scored[name] is None for name in (*metrics, "answer_correct"))


def test_dropped_citations_and_quote_lengths_are_recorded():
    cited = [source("AC 43-9D", 4, "the"), source("AC 43-9D", 4, "shall make an entry")]
    scored = score_item(ANSWERABLE, result(sources=cited, dropped=2), TITLES)
    assert scored["dropped_citations"] == 2
    assert scored["accepted_quote_chars"] == [3, 19]
    assert scored["id"] == "av-01"
    assert scored["type"] == "direct"


# --- R-EVL-06: summary --------------------------------------------------------------------------


def item(item_id: str, kind: str, answerable: bool, language: str = "en") -> dict:
    base = ANSWERABLE if answerable else UNANSWERABLE
    return {**base, "id": item_id, "type": kind, "language": language}


def scored_set() -> list[dict]:
    good = [source("AC 43-9D", 4, "shall make an entry in the record")]
    short = [source("AC 43-9D", 4, "the"), source("AC 43-9D", 4, "an entry")]
    runs = [
        (item("d1", "direct", True), result(sources=good, dropped=1)),
        (item("d2", "direct", True), result(sources=short, verdicts=(True, False))),
        (item("h1", "hard", True), result("refused_unverified", verdicts=())),
        (item("u1", "unanswerable", False), result("refused_no_evidence", verdicts=())),
        (item("u2", "unanswerable", False), result("error", None, verdicts=())),
        (item("x1", "cross_language", True, "pt"), result(language="pt", sources=good)),
        (item("x2", "cross_language", True, "pt"), result(language="pt", sources=short, dropped=2)),
    ]
    return [score_item(golden, outcome, TITLES) for golden, outcome in runs]


def test_summary_rates_exclude_cross_language_and_errors_and_count_them_apart():
    summary = summarize(scored_set(), short_quote_chars=20)
    metrics = summary["metrics"]

    assert (metrics["answer_correct"]["count"], metrics["answer_correct"]["n"]) == (1, 3)
    assert (metrics["undue_refusal"]["count"], metrics["undue_refusal"]["n"]) == (1, 3)
    assert (metrics["correct_refusal"]["count"], metrics["correct_refusal"]["n"]) == (1, 1)
    assert (metrics["citation_correct"]["count"], metrics["citation_correct"]["n"]) == (2, 2)
    assert (metrics["language_correct"]["count"], metrics["language_correct"]["n"]) == (2, 2)
    assert metrics["answer_correct"]["rate"] == pytest.approx(1 / 3)
    low, high = wilson_interval(1, 3)
    assert metrics["answer_correct"]["low"] == pytest.approx(low)
    assert metrics["answer_correct"]["high"] == pytest.approx(high)

    cross = summary["cross_language"]["answer_correct"]
    assert cross == {"count": 2, "n": 2}
    assert summary["errors"] == 1
    assert summary["disagreements"] == 1
    assert summary["judge_unavailable"] == 0
    assert summary["dropped_citations"] == 3


def test_short_quote_answers_counts_answers_whose_longest_quote_is_short():
    summary = summarize(scored_set(), short_quote_chars=20)
    # Answered: d1 (longest 33), d2 (longest 8), x1 (33), x2 (8).
    assert summary["short_quote_answers"] == {"count": 2, "n": 4, "chars": 20}
    assert summarize(scored_set(), short_quote_chars=9)["short_quote_answers"]["count"] == 2
    assert summarize(scored_set(), short_quote_chars=8)["short_quote_answers"]["count"] == 0


# --- R-EVL-07: table header ---------------------------------------------------------------------


def test_markdown_header_names_models_version_and_ai_judging():
    meta = {
        "tenant": "aviation",
        "date": "2026-12-09",
        "answer_models": ["free-gemini (gemini-3.5-flash-lite)", "free-groq (openai/gpt-oss-120b)"],
        "embedding_model": "gemini-embedding-001",
        "golden_version": "0123456789ab",
        "items": 7,
        "limit": None,
    }
    text = render_markdown(meta, summarize(scored_set(), short_quote_chars=20))
    for expected in (
        "aviation",
        "2026-12-09",
        "free-gemini (gemini-3.5-flash-lite)",
        "free-groq (openai/gpt-oss-120b)",
        "gemini-embedding-001",
        "0123456789ab",
        "The golden set and the judging were produced by AI agents; no human review (D-012).",
        "1/3",
        "Cross-language",
        "2/2",
    ):
        assert expected in text
