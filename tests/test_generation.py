import json
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from google import genai

from src.generation import ask, verify

HIT = dict(document_title="Relatório A", document_id=str(uuid4()), chunk_id="abc",
           source_url="https://www.gov.br/antt/a.pdf", page_number=15,
           content="Custo fixo de\nR$ 10 por mês.")


def draft(source=1, quote="Custo fixo de R$ 10 por mês.", text="O custo mensal é R$ 10."):
    return json.dumps(dict(blocks=[dict(text=text, evidence=[dict(source=source,quote=quote)])]))


@pytest.mark.parametrize("raw", [None, "inválido", draft(0), draft(-1), draft(2), draft(True),
                                 draft(quote="R$ 100"), draft(quote=" "), draft(text="X [9]"),
                                 '{"blocks":[{"text":"X","evidence":[]}]}'])
def test_invalid(raw):
    answer = verify(raw, [HIT])
    assert answer.status == "unverified" and not answer.sources


def test_no_results():
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = []
    result = ask(db, ai, "valor?", [HIT["document_id"]], model="flash")
    assert result.status == "insufficient"
    ai.models.generate_content.assert_not_called()
    assert verify('{"blocks":[]}', [HIT]).status == "insufficient"


def test_order():
    data = json.loads(draft(2))
    data["blocks"] *= 2
    result = verify(json.dumps(data), [HIT, dict(HIT, page_number=21)])
    assert len(result.sources) == 1 and result.sources[0]["page"] == 21
    assert result.text.count("[1]") == 2


@pytest.mark.parametrize("mode", ["answer", "post"])
def test_sdk(monkeypatch, mode):
    db = Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]

    def send(self, request, **kwargs):
        payload = json.loads(request.content)
        assert "systemInstruction" in payload
        assert HIT["chunk_id"] not in payload["contents"][0]["parts"][0]["text"]
        part = {"text": draft()}
        return httpx.Response(200, request=request, json={
            "candidates":[{"content":{"role":"model","parts":[part]}}]})

    monkeypatch.setattr(httpx.Client, "send", send)
    with genai.Client(api_key="fake", vertexai=False) as ai:
        result = ask(db, ai, "valor?", [HIT["document_id"]], model="flash", mode=mode)
    assert result.status == "ok" and result.sources[0]["url"] == HIT["source_url"]


@pytest.mark.parametrize("code,expected", [(404, "GEMINI_GENERATION_MODEL"), (429, "limite"),
                                           (403, "recusado"), (400, "rejeitou")])
def test_generation_failure(code, expected, caplog):
    from src.generation import GenerationFailure
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]
    error = RuntimeError("segredo")
    error.code = code
    ai.models.generate_content.side_effect = error
    with pytest.raises(GenerationFailure, match=expected) as caught:
        ask(db, ai, "pergunta privada", [HIT["document_id"]], model="flash")
    assert "segredo" not in str(caught.value) + caplog.text
    assert "pergunta privada" not in caplog.text
    assert f"status={code}" in caplog.text


@pytest.mark.parametrize("recover", [True, False])
def test_service_unavailable(monkeypatch, recover):
    from src.config import Settings
    db = Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]
    calls = []

    def send(self, request, **kwargs):
        calls.append(request.url.path)
        if recover and len(calls) == 2:
            return httpx.Response(200, request=request, json={
                "candidates": [{"content": {"role": "model", "parts": [{"text": draft()}]}}]})
        return httpx.Response(503, request=request, json={
            "error": {"code": 503, "status": "UNAVAILABLE", "message": "busy"}})

    monkeypatch.setattr(httpx.Client, "send", send)
    with Settings("https://demo.supabase.co", "fake", "fake").ai() as ai:
        result = ask(db, ai, "valor?", [HIT["document_id"]], model="gemini-helium")
    assert "gemini-helium" in calls[0] and "gemini-4-hydrogen" in calls[1]
    assert len(calls) == 2 and db.rpc.call_count == 1
    assert result.status == ("ok" if recover else "excerpts")
    if not recover:
        assert result.sources[0]["quotes"] == [HIT["content"]]


def test_cite_continuation_after_original_six():
    db, ai = Mock(), Mock()
    tail = dict(HIT, page_number=53, chunk_index=1, chunk_id="extra",
                content_type="text", content="risco de acidente e roubo")
    db.rpc.return_value.execute.return_value.data = [dict(HIT, chunk_id=str(i), content=f"Trecho {i}") for i in range(6)] + [tail]
    ai.models.generate_content.return_value.text = draft(
        7, tail["content"], "A proposta inclui risco de acidente e roubo.")
    result = ask(db, ai, "Quais custos fixos?", [HIT["document_id"]], model="flash")
    sent = json.loads(ai.models.generate_content.call_args.kwargs["contents"])
    assert sent["sources"][6]["position"] == 1
    assert result.sources[0]["page"] == 53
    assert result.sources[0]["quotes"] == [tail["content"]]


def test_follow_up_uses_history_but_requires_fresh_quotes():
    db, ai = Mock(), Mock()
    prior = verify(draft(), [HIT])
    db.rpc.return_value.execute.return_value.data = [dict(HIT, content="Novo trecho")]
    ai.models.generate_content.return_value.text = draft()
    result = ask(db, ai, "E esses valores?", [HIT["document_id"]], model="flash",
                 history=[("Quais custos fixos?", prior)])
    query = db.rpc.call_args.args[1]["question"]
    assert query.startswith("E esses valores?") and "custos fixos" in query
    sent = json.loads(ai.models.generate_content.call_args.kwargs["contents"])
    assert sent["question"] == "E esses valores?"
    assert "R$ 10" in sent["history"][0]["answer"]
    assert "[1]" not in sent["history"][0]["answer"]
    assert result.status == "excerpts"
    assert result.sources[0]["quotes"] == ["Novo trecho"]
    assert "R$ 10" not in result.text and not result.markdown


def test_bounded_memory_and_topic_change():
    from src.conversation import contextualize
    ok = verify(draft(), [HIT])
    history = [("antiga", ok), ("x" * 900, ok), ("ignorar", verify("{}", [HIT])), ("última", ok)]
    query, recent = contextualize("Quanto custa o diesel?", history)
    assert query == "Quanto custa o diesel?"
    assert recent == []
    _, recent = contextualize("E o terceiro item?", history)
    assert [t["question"] for t in recent] == ["x" * 400, "última"]
    assert len(contextualize("E " + "a" * 1998, history)[0]) == 2000
    assert "última" in contextualize("Como é calculado?", history)[0]


def test_cited_markdown():
    block = json.loads(draft())["blocks"][0]
    blocks = [dict(block, kind=k, label="Item | teste") for k in
              ("paragraph", "bullet", "bullet", "row", "row")]
    result = verify(json.dumps(dict(blocks=blocks)), [HIT])
    assert result.markdown.count("| Item | Detalhes | Fontes |") == 1
    assert result.markdown.count("[1]") == 5
    assert result.markdown.count("- **Item") == 2
    assert r"Item \| teste" in result.markdown and r"R\$ 10" in result.markdown
    for bad in ("https://example.org", "[7]"):
        blocks[-1]["label"] = bad
        assert verify(json.dumps(dict(blocks=blocks)), [HIT]).status == "unverified"


def test_heading_missing_preserves_verified_text():
    data = json.loads(draft())
    data["blocks"][0]["kind"] = "row"
    answer = verify(json.dumps(data), [HIT])
    assert answer.status == "ok" and "[1]" in answer.markdown
    assert "| Item" not in answer.markdown


def test_literal_quote_normalization():
    import unicodedata
    quote = unicodedata.normalize("NFD", "“Custo fixo de R$ 10 por mês.”")
    assert verify(draft(quote=quote), [HIT]).status == "ok"
    for altered in ("“R$ 100”", "“ ”", "R$ ... mês", "R$ 10 por ano"):
        assert verify(draft(quote=altered), [HIT]).status == "unverified"


def test_citation_log_is_private(caplog):
    verify(draft(quote="dado privado"), [HIT])
    assert "motivo=citacao_nao_encontrada" in caplog.text
    assert "dado privado" not in caplog.text


@pytest.mark.parametrize("failure", [408, 504, httpx.ReadTimeout("privado"), TimeoutError()])
def test_generation_timeout_preserves_sources(failure, caplog):
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]
    if isinstance(failure, int):
        error = RuntimeError("privado")
        error.code = failure
    else:
        error = failure
    ai.models.generate_content.side_effect = error
    result = ask(db, ai, "pergunta privada", [HIT["document_id"]], model="flash")
    assert result.status == "excerpts" and "tempo de espera" in result.text
    assert result.sources[0]["quotes"] == [HIT["content"]]
    assert result.sources[0]["page"] == HIT["page_number"]
    assert result.sources[0]["url"] == HIT["source_url"]
    assert "duracao_ms=" in caplog.text and "privad" not in caplog.text
    assert ai.models.generate_content.call_count == db.rpc.call_count == 1


def test_heading_and_pdf_links_only_in_verified_markdown():
    raw = json.loads(draft())
    raw["blocks"][0]["label"] = "Custos fixos"
    answer = verify(json.dumps(raw), [HIT])
    assert answer.markdown.startswith("#### Custos fixos")
    assert "[1](https://www.gov.br/antt/a.pdf#page=15)" in answer.markdown
    assert "[1]" in answer.text and "https" not in answer.text
    unsafe = verify(draft(), [dict(HIT, source_url="https://www.gov.br.example.org/doc")])
    assert "https" not in unsafe.markdown


def test_follow_up_table_and_topic_switch():
    from src.conversation import contextualize
    history = [("Quais custos fixos?", verify(draft(), [HIT]))]
    assert "custos fixos" in contextualize("Em tabela, por favor", history)[0]
    assert contextualize("Quanto custa o diesel?", history)[1] == []


@pytest.mark.parametrize("failure", [408, 429, 500, 502, 503, 504, httpx.ReadTimeout("privado")])
def test_shared_budget_and_single_retrieval(failure, monkeypatch, caplog):
    from src import generation
    caplog.set_level("INFO", logger="src.generation")
    clock = [0]
    monkeypatch.setattr(generation, "monotonic", lambda: clock[0])
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]

    def generate(**kwargs):
        if kwargs["model"] == "models/gemini-helium":
            clock[0] += 5
            if isinstance(failure, int):
                error = RuntimeError("privado")
                error.code = failure
                raise error
            raise failure
        return Mock(text=draft())

    ai.models.generate_content.side_effect = generate
    result = ask(db, ai, "privado", [HIT["document_id"]], model="models/gemini-helium")
    first, second = ai.models.generate_content.call_args_list
    assert first.kwargs["config"].http_options.timeout == 6000
    assert second.kwargs["config"].http_options.timeout == 6000
    assert second.kwargs["model"] == "gemini-4-hydrogen"
    assert first.kwargs["contents"] == second.kwargs["contents"]
    assert result.status == "ok" and db.rpc.call_count == 1
    assert "total_ms=5000" in caplog.text and "privado" not in caplog.text


def test_helium_success_and_invalid_backup_quotes():
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]
    ai.models.generate_content.return_value = Mock(text=draft())
    assert ask(db, ai, "valor?", [HIT["document_id"]], model="gemini-helium").status == "ok"
    ai.models.generate_content.assert_called_once()
    ai.models.generate_content.side_effect = [TimeoutError(), Mock(text=draft(quote="inventado"))]
    assert ask(db, ai, "valor?", [HIT["document_id"]], model="gemini-helium").status == "excerpts"


def test_exhausted_budget_skips_hydrogen(monkeypatch):
    from src import generation
    clock = [0]
    monkeypatch.setattr(generation, "monotonic", lambda: clock[0])
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]

    def slow(**kwargs):
        clock[0] += 56
        raise TimeoutError()

    ai.models.generate_content.side_effect = slow
    assert ask(db, ai, "valor?", [HIT["document_id"]], model="gemini-helium").status == "excerpts"
    ai.models.generate_content.assert_called_once()


def test_duplicate_context_preserves_page_and_quote():
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [
        HIT, dict(HIT, content=HIT["content"].replace("\n", " ")),
        dict(HIT, page_number=53, chunk_id="outro")]
    ai.models.generate_content.return_value.text = draft(2)
    result = ask(db, ai, "Preço?", [HIT["document_id"]], model="flash")
    sent = json.loads(ai.models.generate_content.call_args.kwargs["contents"])
    assert len(sent["sources"]) == 2
    assert result.sources[0]["page"] == 53
    assert result.sources[0]["quotes"] == ["Custo fixo de R$ 10 por mês."]


@pytest.mark.parametrize("failures", [[], [503], [429], [401], [503, 503], ["bad"], ["bad", "bad"]])
def test_groq_route(monkeypatch, caplog, failures):
    from src import groq_api
    monkeypatch.setattr(groq_api, "budget", groq_api.TokenBudget())
    caplog.set_level("INFO", logger="src.generation")
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]
    ai.models.generate_content.return_value.text = draft()
    calls = []

    def post(url, **kwargs):
        assert url == "https://api.groq.com/openai/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer segredo"
        calls.append(kwargs["json"]["model"])
        status = failures[len(calls)-1] if len(calls) <= len(failures) else 200
        raw = draft(quote="inventado") if status == "bad" else draft()
        return httpx.Response(200 if status == "bad" else status, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": raw}}],
                                    "usage": {"total_tokens": 2300}})

    monkeypatch.setattr(httpx, "post", post)
    answer = ask(db, ai, "privado", [HIT["document_id"]], model="gemini-helium", groq_key="segredo")
    assert answer.status == "ok" and db.rpc.call_count == 1
    assert calls == (["openai/gpt-oss-120b"] if failures in ([], [401])
                     else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
    assert ai.models.generate_content.call_count == int(len(failures) == 2 or failures == [401])
    assert "privado" not in caplog.text and "segredo" not in caplog.text
    if not failures:
        assert "tokens=2300" in caplog.text


def test_groq_never_cites_omitted_sources(monkeypatch):
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT, dict(HIT, content="A"*18000)]
    ai.models.generate_content.side_effect = TimeoutError()
    def fake(key, model, system, payload, timeout, max_output):
        assert len(json.loads(payload)["sources"]) == 1
        return draft(source=2, quote="AAA"), 40
    monkeypatch.setattr("src.groq_api.complete", fake)
    result = ask(db, ai, "preço?", [HIT["document_id"]], model="gemini-helium", groq_key="fake")
    assert result.status == "excerpts" and len(result.sources) == 2
    ai.models.generate_content.assert_called_once()


def test_groq_budget(monkeypatch):
    from src import groq_api
    budget = groq_api.TokenBudget()
    monkeypatch.setattr(groq_api, "monotonic", lambda: 0)
    entry = budget.reserve("a", 7000)
    assert budget.reserve("a", 2000) is None
    assert budget.reserve("b", 2000)
    budget.settle(entry, 3000)
    assert budget.reserve("a", 5000)
    monkeypatch.setattr(groq_api, "monotonic", lambda: 61)
    assert budget.reserve("a", 8000)


@pytest.mark.parametrize("tail_in_search", [True, False])
def test_rt1_complete_list_under_groq_limit(monkeypatch, tail_in_search):
    from diagnostics.groq_benchmark import HITS, QUESTION, TABLE
    from src.generation import previous_table
    from src import generation
    head, tail = HITS[:2]
    fillers = [dict(head, page_number=i, content="outro trecho " * 120) for i in range(10)]
    hits = [fillers[0], head, *fillers[1:]] + ([tail] if tail_in_search else [])
    monkeypatch.setattr(generation, "retrieve", lambda *a, **kw: hits)
    db = Mock()
    db.table().select().eq().eq().eq().eq().limit().execute.return_value.data = [
        dict(id="1", content=tail["content"])]
    db.reset_mock()

    def complete(key, model, system, payload, timeout, max_output):
        sources = json.loads(payload)["sources"]
        assert len(sources) < len(hits)
        assert [s["position"] for s in sources[:2]] == [0, 1]
        assert "risco de acidente e roubo" in sources[1]["content"]
        assert "adicional de cargas perigosas" in sources[1]["content"]
        items = ["depreciação do caminhão", "depreciação do implemento",
                 "remuneração do capital do caminhão", "remuneração do implemento",
                 "mão de obra de motoristas", "tributos e taxas",
                 "risco de acidente e roubo", "adicional de cargas perigosas"]
        return json.dumps(dict(blocks=[dict(kind="bullet", label=item, text=item,
            evidence=[dict(source=1 if i < 6 else 2, quote=item)])
            for i, item in enumerate(items)])), 1000

    monkeypatch.setattr(generation.groq_api, "complete", complete)
    result = ask(db, Mock(), QUESTION, ["rt1"], model="gemini-helium", groq_key="test")
    assert len(result.bullets) == 8
    assert db.table.call_count == int(not tail_in_search)
    assert previous_table(TABLE, [(QUESTION, result)], ["rt1"]) is None
    table = previous_table("Em tabela", [(QUESTION, result)], ["rt1"])
    assert "roubo" in table.markdown and "cargas perigosas" in table.markdown
    assert len(table.sources) == 2


def test_last_component_after_long_table(monkeypatch):
    from diagnostics.groq_benchmark import QUESTION, TABLE
    from src import generation
    from src.conversation import referenced_label, cached_answer
    labels = [f"Componente {n}" for n in range(1, 8)] + ["Adicional de cargas perigosas (Cper)"]
    blocks = [dict(kind="bullet", label=name, text="Detalhamento do custo. " * 7,
                   evidence=[dict(source=1, quote="Custo fixo")]) for name in labels]
    prior = verify(json.dumps(dict(blocks=blocks)), [HIT])
    history = [(QUESTION, prior)]
    table = generation.previous_table(TABLE, history, [HIT["document_id"]])
    assert labels[-1] not in table.text[:800]
    history.append((TABLE, table))
    assert referenced_label("A segunda linha?", history) == labels[1]
    assert referenced_label("Item 9", history) == ""
    assert referenced_label("O primeiro item e o último componente?", history) == ""
    assert referenced_label("Detalhe o item 1.2", history) == ""
    assert referenced_label("Explique o oitavo componente", history[:1]) == labels[-1]
    assert cached_answer("Último componente?", [("Último componente?", table)]) is None
    retrieve = Mock(return_value=[dict(HIT, document_title="Relatório Técnico 1",
                                       content="Adicional de cargas perigosas aplicado à carga perigosa.")])
    monkeypatch.setattr(generation, "retrieve", retrieve)
    ai = Mock()
    ai.models.generate_content.return_value.text = draft(quote="Adicional de cargas perigosas",
                                                         text="Aplica-se à carga perigosa.")
    result = ask(None, ai, "Explique melhor o último componente.", [HIT["document_id"]],
                 history=history, model="test")
    query = retrieve.call_args.args[1]
    assert query.startswith(labels[-1]) and "RT 1" in query and "metodologia proposta" in query
    assert labels[-1] in json.loads(ai.models.generate_content.call_args.kwargs["contents"])["question"]
    assert result.status == "ok"


def test_definition_beats_classification(monkeypatch):
    from diagnostics.groq_benchmark import QUESTION, TABLE
    from src import generation
    label = "Custo adicional de cargas perigosas (Cper)"
    prior = generation.Answer(status="ok", text="Tabela", sources=[], item_labels=[label])
    history = [(QUESTION, prior), (TABLE, prior)]
    wrong = dict(HIT, document_title="Relatório Técnico 1", content="Cargas perigosas. Classe 1 Explosivos.")
    monkeypatch.setattr(generation, "retrieve", lambda *a, **kw: [wrong])
    definition = "O custo adicional de carga perigosa equivale às despesas necessárias para adequar o transportador"
    db = Mock()
    builder = db.table().select().in_().eq()
    builder.filter().order().limit().execute.return_value.data = [
        dict(chunk_id="def", document_id=HIT["document_id"], page_number=57, chunk_index=0,
             content_type="text", content=definition,
             documents=dict(title=wrong["document_title"], source_url=HIT["source_url"]))]
    builder.filter.reset_mock()
    ai = Mock()
    ai.models.generate_content.return_value.text = draft(quote=definition, text=definition)
    result = ask(db, ai, "Explique melhor o último componente.", [HIT["document_id"]],
                 history=history, model="test")
    builder.filter.assert_called_once_with("search_vector", "plfts(portuguese)", "Custo adicional cargas perigosas")
    payload = json.loads(ai.models.generate_content.call_args.kwargs["contents"])
    assert [s["page"] for s in payload["sources"]] == [57]
    assert result.sources[0]["page"] == 57


def test_item_search_failure_preserves_hybrid_hits():
    from src.retrieval import item_context
    db = Mock()
    db.table.side_effect = httpx.ReadTimeout("timeout")
    assert item_context(db, "Custo de depreciação", [HIT["document_id"]], [HIT]) == [HIT]


def test_rt1_scoped_before_limit_and_direct_quote_on_retry(monkeypatch):
    from diagnostics.groq_benchmark import QUESTION, TABLE
    from src import generation
    prompt = "Explique melhor o último componente."
    label = "Custo adicional de cargas perigosas (Cper)"
    prior = generation.Answer(status="ok", text="Tabela", item_labels=[label],
        sources=[dict(document_id="rt1", title="Relatório Técnico 1")])
    failed = generation.Answer(status="excerpts", text="Erro", sources=[])
    quote = ("O custo adicional de carga perigosa equivale às despesas necessárias para adequar o "
             "transportador e a composição veicular em conformidade com os requisitos das normas que "
             "regulam o transporte de cargas classificadas como perigosas. Acrescenta-se esse componente "
             "aos custos fixos do transporte dos tipos de cargas perigosas.")
    hit = dict(HIT, document_id="rt1", document_title="Relatório Técnico 1", page_number=57,
               content="15/04/2019\n" + quote)
    retrieve = Mock(return_value=[hit])
    monkeypatch.setattr(generation, "retrieve", retrieve)
    ai = Mock()
    groq = Mock(side_effect=AssertionError("Geração externa inesperada"))
    monkeypatch.setattr(generation, "try_groq", groq)
    result = ask(None, ai, prompt, ["rt1", "rt2", "rt7"], model="test", groq_key="test",
                 history=[(QUESTION, prior), (TABLE, prior), (prompt, failed)])
    assert retrieve.call_args.args[2] == ["rt1"]
    assert result.sources[0]["page"] == 57 and result.sources[0]["quotes"] == [quote]
    assert result.status == "ok" and result.notice
    ai.models.generate_content.assert_not_called()
    groq.assert_not_called()
    assert generation.direct_definition("Custo de depreciação", [hit]) is None


def test_groq_recovery_after_rate_limit(monkeypatch):
    from src import groq_api
    clock = [100.]
    monkeypatch.setattr(groq_api, "monotonic", lambda: clock[0])
    monkeypatch.setattr(groq_api, "budget", groq_api.TokenBudget())
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]
    error = RuntimeError()
    error.code = 503
    ai.models.generate_content.side_effect = error
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs["json"])
        req = httpx.Request("POST", url)
        if len(calls) <= 2:
            return httpx.Response(429, request=req, headers={"Retry-After": "15"})
        return httpx.Response(200, request=req, json={
            "choices": [{"message": {"content": draft()}}], "usage": {"total_tokens": 900}})

    monkeypatch.setattr(httpx, "post", post)

    def query():
        return ask(db, ai, "Qual o valor?", [HIT["document_id"]], model="test", groq_key="test")

    assert "15 s" in query().text
    assert all(entries[0][1] == 0 for entries in groq_api.budget.entries.values())
    clock[0] += 10
    assert "5 s" in query().text
    assert len(calls) == 2
    clock[0] += 5
    assert query().status == "ok"
    assert len(calls) == 3 and calls[-1]["max_completion_tokens"] == 1000
    assert ai.models.generate_content.call_count == 2


def test_pdf_typography_preserves_values():
    hit = dict(HIT, content="Custo “ﬁxo” de R$ 10 por mês.")
    assert verify(draft(quote='Custo "fixo" de R$ 10 por mês.'), [hit]).status == "ok"
    assert verify(draft(quote='Custo "fixo" de R$ 11 por mês.'), [hit]).status == "unverified"


def test_model_windows_independent(monkeypatch):
    from src import groq_api
    monkeypatch.setattr(groq_api, "monotonic", lambda: 5)
    budget = groq_api.TokenBudget()
    entry = budget.reserve("a", 7000)
    assert budget.wait("a", 2000) == 60
    budget.reject("a", entry, 12)
    assert budget.wait("a", 2000) == 12
    assert budget.wait("b", 2000) == 0
    assert groq_api.output_limit("Compare os relatórios", "answer") == 2000
    assert groq_api.retry_seconds(httpx.Response(429)) == 60


@pytest.mark.parametrize("configured", [True, False])
def test_console_fallback_trace(monkeypatch, configured):
    from io import StringIO
    from src import groq_api, telemetry
    import logging

    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(telemetry._console.handlers[0].formatter)
    monkeypatch.setattr(telemetry._console, "handlers", [handler])
    monkeypatch.setattr(groq_api, "budget", groq_api.TokenBudget())
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [dict(HIT, content="documento_privado")]
    error = RuntimeError("mensagem_privada")
    error.code = 503
    ai.models.generate_content.side_effect = error
    request = httpx.Request("POST", groq_api.URL)
    post = Mock(side_effect=[
        httpx.Response(200, request=request, json={
            "choices": [{"message": {"content": draft(quote="texto_inventado")}}]}),
        httpx.Response(429, request=request)])
    monkeypatch.setattr(httpx, "post", post)
    token = telemetry.begin()
    try:
        ask(db, ai, "pergunta_privada", [HIT["document_id"]], model="modelo_privado",
            groq_key="chave_privada" if configured else "")
    finally:
        telemetry.end(token)
    trace = stream.getvalue()
    assert "etapa=busca" in trace and "status=503" in trace
    assert "privad" not in trace and "texto_inventado" not in trace
    assert len({line.split()[0] for line in trace.splitlines()}) == 1
    assert trace.startswith("consulta=")
    if configured:
        assert "saldo_local_antes=8000" in trace and "estimativa=" in trace
        assert "motivo=citacao_nao_encontrada" in trace
        assert "etapa=fallback origem=groq motivo=http_429" in trace
        assert "motivo=fallback_groq" in trace
    else:
        assert "motivo=groq_ausente" in trace
        post.assert_not_called()


def test_extract_late_evidence_and_keep_source(monkeypatch, caplog):
    from src import groq_api
    caplog.set_level("INFO", logger="src.generation")
    db, ai = Mock(), Mock()
    quote = "A distribuição observada foi de 72%."
    hits = [dict(HIT, page_number=i, chunk_id=str(i),
                 content=("Informações gerais sobre transporte. " * 38 +
                          (quote if i == 12 else f"Observação adicional {i}.")))
            for i in range(1, 13)]
    db.rpc.return_value.execute.return_value.data = hits

    def complete(key, name, system, payload, timeout, output):
        sent = json.loads(payload)["sources"]
        assert len((system + payload).encode()) <= 9500
        assert len(sent) > 4
        assert all(s["content"] in hits[s["page"]-1]["content"] for s in sent)
        source = next(s for s in sent if quote in s["content"])
        return draft(source["source"], quote, "A distribuição foi de 72%."), 500

    monkeypatch.setattr(groq_api, "complete", complete)
    result = ask(db, ai, "Qual foi a divisão percentual?", [HIT["document_id"]],
                 model="test", groq_key="test")
    assert result.sources[0]["page"] == 12 and result.sources[0]["chunk_id"] == "12"
    assert "etapa=contexto paginas=" in caplog.text and quote not in caplog.text
    ai.models.generate_content.assert_not_called()


def test_second_model_receives_new_passage(monkeypatch):
    from src import groq_api
    db, ai = Mock(), Mock()
    hits = [dict(HIT, page_number=i, chunk_id=str(i),
                 content=f"Amostra {i} " + "x"*1400) for i in range(1, 13)]
    db.rpc.return_value.execute.return_value.data = hits
    seen = set()

    def complete(key, name, system, payload, timeout, output):
        sent = json.loads(payload)["sources"]
        assert len((system + payload).encode()) <= 9500
        if name == groq_api.MODELS[0]:
            seen.update(s["page"] for s in sent)
            return '{"blocks":[]}', 300
        source = next(s for s in sent if s["page"] not in seen)
        return draft(source["source"], source["content"][:25], "Amostra encontrada."), 500

    monkeypatch.setattr(groq_api, "complete", complete)
    result = ask(db, ai, "Qual o tamanho da amostra?", [HIT["document_id"]],
                 model="test", groq_key="test")
    assert seen and result.status == "ok" and result.sources[0]["page"] not in seen
    ai.models.generate_content.assert_not_called()


def test_tail_only_recovers_list_and_repairs_missing_items(monkeypatch):
    from diagnostics.groq_benchmark import HITS, QUESTION
    from src import generation
    head, tail = HITS[:2]
    monkeypatch.setattr(generation, "retrieve", lambda *a, **k: [tail])
    db = Mock()
    db.table().select().eq().eq().eq().eq().limit().execute.return_value.data = [
        dict(id=head["chunk_id"], content=head["content"])]
    def complete(key, model, system, payload, timeout, output):
        assert [s["position"] for s in json.loads(payload)["sources"]] == [0, 1]
        return json.dumps(dict(blocks=[dict(kind="bullet", label="Motoristas", text="Mão de obra",
            evidence=[dict(source=2, quote="Custo de mão de obra de motoristas")])])), 500
    monkeypatch.setattr(generation.groq_api, "complete", complete)
    result = ask(db, Mock(), QUESTION, ["rt1"], model="x", groq_key="fake")
    assert len(result.bullets) == 8 and result.notice
    assert "depreciação" in result.bullets[0].label
    assert "perigosas" in result.bullets[-1].label


def test_short_timeout_extracts_literal_evidence():
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [HIT]
    ai.models.generate_content.side_effect = TimeoutError()
    result = ask(db, ai, "Qual o custo fixo mensal?", [HIT["document_id"]], model="x")
    assert ai.models.generate_content.call_args.kwargs["config"].http_options.timeout <= 6000
    assert result.status == "excerpts"
    assert "Fonte 1" in result.extract and "R$ 10" in result.extract


def test_smaller_context_with_partial_balance(monkeypatch):
    from src import groq_api
    budget = groq_api.TokenBudget()
    monkeypatch.setattr(groq_api, "budget", budget)
    budget.reserve(groq_api.MODELS[0], 3900)
    db, ai = Mock(), Mock()
    db.rpc.return_value.execute.return_value.data = [
        dict(HIT, page_number=i, content=HIT["content"] + " " + "x"*1200) for i in range(8)]
    def post(url, **kwargs):
        request = kwargs["json"]
        assert request["model"] == groq_api.MODELS[0]
        assert len("".join(m["content"] for m in request["messages"]).encode()) <= 7250
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"message": {"content": draft()}}], "usage": {"total_tokens": 900}})
    monkeypatch.setattr(httpx, "post", post)
    assert ask(db, ai, "Qual o custo?", [HIT["document_id"]], model="x", groq_key="k").status == "ok"
    ai.models.generate_content.assert_not_called()
