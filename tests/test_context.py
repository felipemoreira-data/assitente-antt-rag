import json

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


def test_methodology_filters():
    from diagnostics.groq_benchmark import HITS, QUESTION
    from src.scope import select_scope, intent
    original = dict(HITS[0], page_number=16, content="Tabela 2 - Composição dos custos")
    note = dict(original, content="O item 1.1 do ANEXO I da Resolução ANTT nº 5.820/2018")
    hits = [original, *HITS, note]
    assert intent(QUESTION) == "proposta"
    assert select_scope(QUESTION, hits) == HITS
    assert select_scope(QUESTION, hits[:-1]) == HITS
    old = "Quais componentes da metodologia da Resolução nº 5.820/2018 analisada pelo Relatório Técnico 1?"
    assert select_scope(old, hits) == [original, note]
    compare = "Diferenças entre metodologia original e metodologia proposta?"
    selected = select_scope(compare, hits)
    assert {h["page_number"] for h in selected[:3]} == {16, 53}
    assert intent("Qual resolução está vigente?") == "vigência"
    assert select_scope("Quanto custa o frete?", hits) == hits


def test_explanation_preserves_supporting_passages():
    from diagnostics.groq_benchmark import HITS
    from src.scope import select_scope, repeated_detail
    support = dict(HITS[0], page_number=55, content="custo de oportunidade do capital investido")
    q = "Explique o significado econômico de cada componente da metodologia proposta."
    assert support in select_scope(q, [*HITS, support])
    assert repeated_detail("Tributos e taxas", "Custo de tributos e taxas (Ctrib).")
    assert not repeated_detail("Tributos e taxas", "Incluem o licenciamento do veículo.")


def test_distinguish_reports_with_same_page():
    from diagnostics.groq_benchmark import HITS, QUESTION
    from src.scope import select_scope
    other = dict(HITS[0], document_id="rt2", content="Metodologia original")
    assert other not in select_scope(QUESTION, [other, *HITS])


def test_no_opposite_method_when_only_wrong_evidence_available():
    from diagnostics.groq_benchmark import HITS, QUESTION
    from src.scope import select_scope
    old = dict(HITS[0], page_number=16, content="Resolução ANTT nº 5.820/2018")
    assert select_scope(QUESTION, [old]) == []
    assert select_scope("Quais itens da metodologia original?", HITS) == []


def test_explicit_reports_apply_even_without_methodology():
    from diagnostics.groq_benchmark import HITS
    from src.scope import select_scope
    second = dict(HITS[0], document_id="rt2", document_title="Relatório Técnico 2")
    assert select_scope("Detalhe o RT 2", [*HITS, second]) == [second]
    assert select_scope("Compare os RTs 1 e 7", [second, *HITS]) == HITS


def test_table_followup_keeps_proposal_across_turns(monkeypatch):
    from unittest.mock import Mock
    from diagnostics.groq_benchmark import HITS, QUESTION, TABLE
    from src import generation
    old = dict(HITS[0], page_number=16, content="Tabela 2 - Composição dos custos")
    monkeypatch.setattr(generation, "retrieve", lambda *a, **kw: [old, *HITS])
    ai = Mock()
    ai.models.generate_content.return_value.text = "{}"
    ok = Mock(status="ok", text="Lista")
    history = [(QUESTION, ok)]
    for prompt in (TABLE, "Explique melhor esses componentes."):
        generation.ask(None, ai, prompt, ["rt1"], model="test", history=history)
        payload = json.loads(ai.models.generate_content.call_args.kwargs["contents"])
        assert {s["page"] for s in payload["sources"]} == {53}
        assert "Escopo metodológico solicitado: proposta" in payload["question"]
        history.append((prompt, ok))


def test_followup_switches_report_without_carrying_over_previous_scope(monkeypatch):
    from unittest.mock import Mock
    from diagnostics.groq_benchmark import HITS, QUESTION
    from src import generation
    second = dict(HITS[0], document_id="rt2", document_title="Relatório Técnico 2",
                  content="Estrutura original do segundo relatório.")
    monkeypatch.setattr(generation, "retrieve", lambda *a, **kw: [*HITS, second])
    ai = Mock()
    ai.models.generate_content.return_value.text = "{}"
    generation.ask(None, ai, "E no RT 2?", ["rt1", "rt2"], model="test",
                   history=[(QUESTION, Mock(status="ok", text="Lista"))])
    payload = json.loads(ai.models.generate_content.call_args.kwargs["contents"])
    assert [s["title"] for s in payload["sources"]] == ["Relatório Técnico 2"]
