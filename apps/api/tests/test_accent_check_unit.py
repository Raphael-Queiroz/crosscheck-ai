"""Acceptance tests for T-029a: accent check helpers and CLI (no database, no network)."""

from types import SimpleNamespace

import pytest

from app.accent_check import main, reference_rank, strip_accents


def test_strip_accents_removes_marks_and_keeps_plain_text():
    assert (
        strip_accents("Qual é o horário da recepção? Ação, pão, Über, à, ê, õ")
        == "Qual e o horario da recepcao? Acao, pao, Uber, a, e, o"
    )
    plain = "How long must maintenance records be kept?"
    assert strip_accents(plain) == plain
    once = strip_accents("Preparo de exames: jejum de 8 horas.")
    assert strip_accents(once) == once


def test_reference_rank_finds_first_matching_page():
    titles = {"preparo": "Preparo de Exames", "guia": "Guia do Paciente"}
    hits = [
        SimpleNamespace(title="Guia do Paciente", page=2),
        SimpleNamespace(title="Preparo de Exames", page=3),
        SimpleNamespace(title="Guia do Paciente", page=8),
    ]
    sources = [
        {"document_slug": "guia", "page": 8},
        {"document_slug": "preparo", "page": 3},
    ]
    assert reference_rank(hits, sources, titles) == 2
    assert reference_rank(hits, [{"document_slug": "guia", "page": 9}], titles) is None
    assert reference_rank([], sources, titles) is None


def test_reference_rank_rejects_unknown_slug():
    hits = [SimpleNamespace(title="Guia do Paciente", page=8)]
    with pytest.raises(ValueError):
        reference_rank(hits, [{"document_slug": "missing", "page": 8}], {"guia": "Guia"})


def test_cli_requires_cap_and_interval(capsys):
    for argv in (
        ["clinic"],
        ["clinic", "--max-paid-usd", "0.001"],
        ["clinic", "--interval-seconds", "1"],
    ):
        with pytest.raises(SystemExit) as exc:
            main(argv)
        assert exc.value.code == 2

    assert main(["clinic", "--max-paid-usd", "-0.001", "--interval-seconds", "1"]) == 1
    assert main(["clinic", "--max-paid-usd", "0.001", "--interval-seconds", "-1"]) == 1
    err = capsys.readouterr().err
    assert err.strip()
