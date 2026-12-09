"""Acceptance tests for T-025: citation verification, outcomes, sources and related pages."""

import uuid

import pytest

from app.answer import Answer, AnswerResult
from app.providers import Generation
from app.search import Hit
from app.text import normalize
from app.verify import RELATED_MAX, find_quote, refuse_no_evidence, verify

HANDBOOK = uuid.UUID("11111111-1111-4111-8111-111111111111")
CIRCULAR = uuid.UUID("22222222-2222-4222-8222-222222222222")
GUIDE = uuid.UUID("33333333-3333-4333-8333-333333333333")

RECORD_TEXT = (
    "Each person who maintains, performs preventive maintenance, rebuilds, or alters an "
    "aircraft shall make an entry in the maintenance record of that equipment containing a "
    "description of work performed, the date of completion, and the name of the person "
    "performing the work."
)
RETENTION_TEXT = (
    "The owner or operator shall retain the records of maintenance until the work is "
    "repeated or superseded by other work or for 1 year after the work is performed."
)
HOURS_TEXT = (
    "A Clínica Serra Clara atende de segunda a sexta-feira, das 7h às 19h,\n"
    "e aos  Sábados, das 8h às 12h. Não há atendimento aos domingos e feriados."
)
PARKING_TEXT = "O estacionamento conveniado fica na Rua das Acácias, 120, ao lado da recepção."


def hit(text: str, document_id=HANDBOOK, title="AC 43-9D", page=4, revision="D") -> Hit:
    return Hit(
        chunk_id=uuid.uuid4(),
        document_id=document_id,
        title=title,
        revision=revision,
        page=page,
        ordinal=0,
        text=text,
        similarity=0.7,
        score=0.03,
    )


AVIATION = [
    hit(RECORD_TEXT, page=4),
    hit(RETENTION_TEXT, page=5),
]
CLINIC = [
    hit(HOURS_TEXT, document_id=GUIDE, title="Guia do paciente", page=2, revision="2026-01"),
    hit(PARKING_TEXT, document_id=GUIDE, title="Guia do paciente", page=3, revision="2026-01"),
]


def ok(statements, answerable=True, language="en") -> AnswerResult:
    answer = Answer.model_validate(
        {
            "answerable": answerable,
            "language": language,
            "statements": [
                {"text": text, "citations": [{"chunk": c, "quote": q} for c, q in cites]}
                for text, cites in statements
            ],
        }
    )
    return AnswerResult(outcome="ok", answer=answer, generations=(Generation(outcome="ok"),))


RECORD_STATEMENT = (
    "The entry must describe the work, its completion date and who did it.",
    [(1, "description of work performed, the date of completion")],
)
RETENTION_STATEMENT = (
    "Records are kept for one year or until the work is repeated or superseded.",
    [(2, "for 1 year after the work is performed")],
)


# --- R-ANS-02 --------------------------------------------------------------------------------


def test_a_literal_quote_is_verified():
    verified = verify(ok([RETENTION_STATEMENT]), AVIATION)

    assert verified.outcome == "answered"
    assert verified.sources[0]["quote"] == "for 1 year after the work is performed"


def test_a_quote_that_differs_only_in_spacing_and_case_is_verified():
    statement = (
        "Aos sábados a clínica atende das 8h às 12h.",
        [(1, "e aos sábados,   das 8h\nàs 12h")],
    )

    verified = verify(ok([statement], language="pt"), CLINIC)

    assert verified.outcome == "answered"
    assert verified.statements == [{"text": statement[0], "sources": [1]}]


def test_an_altered_quote_is_dropped():
    altered = ("Records are kept for two years.", [(2, "for 2 years after the work is performed")])

    verified = verify(ok([RECORD_STATEMENT, altered]), AVIATION)

    assert verified.outcome == "partially_verified"
    assert [s["text"] for s in verified.statements] == [RECORD_STATEMENT[0]]


def test_a_quote_from_another_chunk_is_dropped():
    wrong_chunk = (RETENTION_STATEMENT[0], [(1, "for 1 year after the work is performed")])

    verified = verify(ok([RECORD_STATEMENT, wrong_chunk]), AVIATION)

    assert verified.outcome == "partially_verified"
    assert len(verified.statements) == 1
    assert len(verified.sources) == 1


@pytest.mark.parametrize("chunk", [0, -1, 3])
def test_a_chunk_number_that_was_not_sent_is_dropped(chunk):
    # -1 must not reach the last chunk through Python's negative indexing.
    not_sent = (
        "Records are kept for one year.",
        [(chunk, "for 1 year after the work is performed")],
    )

    verified = verify(ok([RECORD_STATEMENT, not_sent]), AVIATION)

    assert verified.outcome == "partially_verified"
    assert [s["text"] for s in verified.statements] == [RECORD_STATEMENT[0]]


# --- R-ANS-03 --------------------------------------------------------------------------------


def test_every_statement_verified_is_answered():
    verified = verify(ok([RECORD_STATEMENT, RETENTION_STATEMENT]), AVIATION)

    assert verified.outcome == "answered"
    assert verified.language == "en"
    assert verified.statements == [
        {"text": RECORD_STATEMENT[0], "sources": [1]},
        {"text": RETENTION_STATEMENT[0], "sources": [2]},
    ]
    assert verified.related == []


def test_a_removed_statement_makes_the_answer_partially_verified():
    invented = ("Records must be kept on paper.", [(2, "records must be kept on paper")])

    verified = verify(ok([invented, RETENTION_STATEMENT]), AVIATION)

    assert verified.outcome == "partially_verified"
    assert verified.statements == [{"text": RETENTION_STATEMENT[0], "sources": [1]}]
    assert [s["quote"] for s in verified.sources] == ["for 1 year after the work is performed"]


def test_a_statement_that_keeps_one_good_citation_stays():
    mixed = (
        RETENTION_STATEMENT[0],
        [(2, "for five years"), (2, "until the work is repeated or superseded by other work")],
    )

    verified = verify(ok([mixed]), AVIATION)

    assert verified.outcome == "answered"
    assert verified.statements == [{"text": mixed[0], "sources": [1]}]
    assert verified.sources[0]["quote"] == "until the work is repeated or superseded by other work"


# --- R-ANS-04 --------------------------------------------------------------------------------


def assert_nothing_shown(verified):
    assert verified.statements == []
    assert verified.sources == []


def test_no_statement_left_is_refused_unverified():
    invented = ("The clinic opens on Sundays.", [(1, "abre aos domingos")])

    verified = verify(ok([invented], language="en"), CLINIC)

    assert verified.outcome == "refused_unverified"
    assert_nothing_shown(verified)
    assert verified.language == "en"


def test_a_model_refusal_is_refused_no_evidence_even_with_statements():
    # The quote would verify, but a refusal by the model never shows text.
    verified = verify(ok([RETENTION_STATEMENT], answerable=False), AVIATION)

    assert verified.outcome == "refused_no_evidence"
    assert_nothing_shown(verified)


def test_invalid_output_twice_is_refused_unverified():
    result = AnswerResult(
        outcome="invalid",
        answer=None,
        generations=(Generation(outcome="ok"), Generation(outcome="ok")),
    )

    verified = verify(result, CLINIC)

    assert verified.outcome == "refused_unverified"
    assert_nothing_shown(verified)
    assert verified.language is None


@pytest.mark.parametrize("outcome", ["limit_reached", "error"])
def test_a_provider_limit_or_error_passes_through_with_nothing_shown(outcome):
    result = AnswerResult(outcome=outcome, answer=None, generations=(Generation(outcome=outcome),))

    verified = verify(result, CLINIC)

    assert verified.outcome == outcome
    assert_nothing_shown(verified)
    assert verified.related == []
    assert verified.language is None


# --- R-ANS-06 --------------------------------------------------------------------------------


def test_a_refusal_lists_up_to_three_related_pages_without_quotes():
    hits = [
        hit("a", document_id=HANDBOOK, title="Handbook", page=7),
        hit("b", document_id=HANDBOOK, title="Handbook", page=7),  # same page: listed once
        hit("c", document_id=CIRCULAR, title="AC 43.13-1B", page=7),
        hit("d", document_id=HANDBOOK, title="Handbook", page=9),
        hit("e", document_id=GUIDE, title="Guide", page=1),
    ]

    verified = verify(ok([], answerable=False), hits)

    assert RELATED_MAX == 3
    assert verified.related == [
        {"title": "Handbook", "page": 7, "url": f"/v1/documents/{HANDBOOK}/file#page=7"},
        {"title": "AC 43.13-1B", "page": 7, "url": f"/v1/documents/{CIRCULAR}/file#page=7"},
        {"title": "Handbook", "page": 9, "url": f"/v1/documents/{HANDBOOK}/file#page=9"},
    ]


def test_an_answer_lists_no_related_pages():
    verified = verify(ok([RECORD_STATEMENT]), AVIATION)

    assert verified.related == []


def test_refusing_for_lack_of_evidence_lists_related_pages():
    verified = refuse_no_evidence(CLINIC)

    assert verified.outcome == "refused_no_evidence"
    assert verified.language is None
    assert_nothing_shown(verified)
    assert [(r["title"], r["page"]) for r in verified.related] == [
        ("Guia do paciente", 2),
        ("Guia do paciente", 3),
    ]
    assert refuse_no_evidence([]).related == []


# --- R-LNG-02 --------------------------------------------------------------------------------


def test_the_source_quote_is_the_chunk_text_not_the_model_copy():
    statement = ("On Saturdays the clinic is open from 8 to 12.", [(1, "E AOS SÁBADOS, DAS 8H")])

    verified = verify(ok([statement]), CLINIC)

    quote = verified.sources[0]["quote"]
    assert quote == "e aos  Sábados, das 8h"
    assert quote in HOURS_TEXT


def test_a_portuguese_quote_stays_portuguese_in_an_english_answer():
    statement = (
        "The partner parking lot is at 120 Acácias Street, next to the reception.",
        [(2, "Rua das Acácias, 120, ao lado da recepção")],
    )

    verified = verify(ok([statement], language="en"), CLINIC)

    assert verified.language == "en"
    assert verified.sources[0]["quote"] == "Rua das Acácias, 120, ao lado da recepção"
    assert verified.sources[0]["quote"] in PARKING_TEXT


@pytest.mark.parametrize(
    ("quote", "chunk_text", "expected"),
    [
        ("STRASSE 5", "Die Straße 5 ist gesperrt.", "Straße 5"),
        ("strasse", "Die Straße 5 ist gesperrt.", "Straße"),
        ("die  stra", "Die Straße 5", "Die Stra"),
        ("se 5", "Die Straße 5", "ße 5"),
        ("sábados, das", "e aos\n\tSábados, das 8h", "Sábados, das"),
    ],
)
def test_find_quote_returns_a_substring_when_casefold_changes_length(quote, chunk_text, expected):
    span = find_quote(quote, chunk_text)

    assert span == expected
    assert span in chunk_text
    assert normalize(quote) in normalize(span)


@pytest.mark.parametrize("quote", ["", "   ", "\n\t"])
def test_find_quote_finds_nothing_for_a_blank_quote(quote):
    assert find_quote(quote, RECORD_TEXT) is None
    assert find_quote("not in this chunk", RECORD_TEXT) is None


# --- Sources ---------------------------------------------------------------------------------


def test_sources_are_numbered_by_first_citation_and_shared():
    first = (
        "Saturday hours are 8 to 12.",
        [(1, "aos  Sábados, das 8h às 12h"), (2, "Rua das Acácias")],
    )
    second = (
        "There is no service on Sundays, but Saturdays are open.",
        [
            (1, "Não há atendimento aos domingos"),
            (1, "AOS SÁBADOS, DAS 8H ÀS 12H"),  # the same span as source 1
            (1, "aos sábados, das 8h às 12h"),  # cited twice in one statement: listed once
        ],
    )

    verified = verify(ok([first, second], language="en"), CLINIC)

    assert verified.statements == [
        {"text": first[0], "sources": [1, 2]},
        {"text": second[0], "sources": [3, 1]},
    ]
    assert [s["n"] for s in verified.sources] == [1, 2, 3]
    assert [s["quote"] for s in verified.sources] == [
        "aos  Sábados, das 8h às 12h",
        "Rua das Acácias",
        "Não há atendimento aos domingos",
    ]


def test_a_source_carries_document_page_revision_and_link():
    verified = verify(ok([RETENTION_STATEMENT]), AVIATION)

    assert verified.sources == [
        {
            "n": 1,
            "document_id": str(HANDBOOK),
            "title": "AC 43-9D",
            "page": 5,
            "quote": "for 1 year after the work is performed",
            "revision": "D",
            "url": f"/v1/documents/{HANDBOOK}/file#page=5",
        }
    ]
