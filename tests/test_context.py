import pytest

from src.retrieval import compact_header, rank_context
from src.generation import normalize
from diagnostics.groq_benchmark import TEXTS


def candidate(i, text):
    return dict(document_id=i, document_title=f"Relatório Técnico {i} — FEALQ", content=text)


@pytest.mark.parametrize("number", range(1, 9))
def test_selected_report(number):
    hits = [candidate(i, "Custo operacional") for i in range(1, 9)]
    ranked = rank_context(f"Qual o custo no Relatório Técnico {number}?", hits)
    assert ranked[0]["document_id"] == number
    assert len(ranked) == 8


def test_comparison():
    hits = [candidate(1, "frete"), candidate(1, "piso"), candidate(5, "piso"), candidate(4, "frete")]
    ranked = rank_context("Compare os relatórios 1 e 4 sobre o frete", hits)
    assert {h["document_id"] for h in ranked[:2]} == {1, 4}


def test_exact_reference_and_index():
    hits = [candidate(1, "5.820/2018 ........ 10 ......... 11"), candidate(1, "Frete"),
            candidate(1, "Resolução 5.820/2018")]
    assert rank_context("O que prevê a Resolução 5.820/2018?", hits)[0] == hits[-1]


def test_preserve_literal_content_and_date():
    raw = normalize(TEXTS[0])
    short = compact_header("Quais são os custos?", raw)
    assert raw.endswith(short) and len(short) < len(raw)
    assert "15/04/2019" in short
    assert compact_header("Qual o título do projeto?", raw) == raw
