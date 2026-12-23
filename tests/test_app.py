from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from streamlit.testing.v1 import AppTest

from src.config import Settings
from src.generation import Answer


def reservations(rpc):
    return sum(c.args[0] == "reserve_chat" for c in rpc.call_args_list)


@pytest.fixture
def ui(monkeypatch):
    db = Mock()
    db.rpc.return_value.execute.return_value.data = True
    monkeypatch.setattr(Settings, "database", lambda _: db)
    auth = db.auth.sign_in_with_password.return_value
    auth.user.app_metadata = {"antt_reader": True}
    docs = db.table.return_value.select.return_value.eq.return_value.order.return_value.execute.return_value
    docs.data = [dict(id=str(uuid4()), title="Relatório 1")]
    ask = Mock(return_value=Answer(status="ok", text="Frete [1]", sources=[
        dict(number=1, title="Relatório 1", page=12, quotes=["Frete"], url="https://www.gov.br/a.pdf")]))
    monkeypatch.setattr("src.generation.ask", ask)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=10)
    app.secrets.update(SUPABASE_URL="https://demo.supabase.co", SUPABASE_PUBLISHABLE_KEY="sb_publishable_demo",
                       GEMINI_API_KEY="fake", GEMINI_GENERATION_MODEL="flash")
    return app, auth, docs, ask


def enter(app):
    app.run()
    app.text_input[0].set_value("user@example.org")
    app.text_input[1].set_value("fake")
    app.button[0].click().run()
    assert not app.exception


def test_access(ui):
    app, auth, _, _ = ui
    auth.user.app_metadata = {}
    enter(app)
    assert app.error and not app.chat_input


def test_empty(ui):
    app, _, docs, _ = ui
    docs.data = []
    enter(app)
    assert app.info and not app.chat_input


def test_chat(ui):
    app, _, _, ask = ui
    enter(app)
    app.chat_input[0].set_value("Custos?").run()
    assert app.expander and len(app.chat_message) == 2
    app.radio[0].set_value("Criar publicação").run()
    assert not app.chat_message
    app.chat_input[0].set_value("Post").run()
    assert ask.call_args.kwargs["mode"] == "post"
    next(b for b in app.button if b.label == "Nova conversa").click().run()
    assert not app.chat_message
    app.multiselect[0].set_value([]).run()
    assert not app.chat_input and app.info
    next(b for b in app.button if b.label == "Sair").click().run()
    assert len(app.text_input)==2 and not app.exception


def test_error_redaction(ui):
    app, _, _, ask = ui
    enter(app)
    ask.side_effect = RuntimeError("credencial confidencial")
    app.chat_input[0].set_value("Preço?").run()
    assert app.error and "credencial" not in app.error[0].value
    assert not app.exception


def test_no_evidence(ui):
    app, _, _, ask = ui
    ask.return_value = Answer(status="insufficient", text="Sem evidência", sources=[])
    enter(app)
    app.chat_input[0].set_value("Preço?").run()
    assert app.info[0].value == "Sem evidência" and not app.expander


@pytest.mark.parametrize("result", [False, None, "true"])
def test_chat_denied(ui, result):
    app, _, _, ask = ui
    enter(app)
    rpc = app.session_state["db"].rpc
    rpc.return_value.execute.return_value.data = result
    app.chat_input[0].set_value("Preço?").run()
    assert reservations(rpc) == 1
    assert app.warning and not app.exception
    ask.assert_not_called()


def test_chat_budget_unavailable(ui):
    app, _, _, ask = ui
    enter(app)
    app.session_state["db"].rpc.side_effect = RuntimeError("privado")
    app.chat_input[0].set_value("Preço?").run()
    assert app.error and "privado" not in app.error[0].value
    ask.assert_not_called()


def test_excerpts(ui):
    app, _, _, ask = ui
    ask.return_value.status = "excerpts"
    ask.return_value.text = "Gemini indisponível"
    enter(app)
    app.chat_input[0].set_value("Preço?").run()
    assert app.warning and app.expander and not app.exception
    assert any("Página 12" in t.value for t in app.text)
    assert reservations(app.session_state["db"].rpc) == 1


def test_session_context_and_markdown(ui):
    app, _, _, ask = ui
    ask.return_value.markdown = "**Frete** [1]"
    enter(app)
    for i in range(5):
        app.chat_input[0].set_value(f"Pergunta {i}").run()
        assert len(ask.call_args.kwargs["history"]) == min(i, 3)
    assert any(m.value == "**Frete** [1]" for m in app.markdown)
    next(b for b in app.button if b.label == "Nova conversa").click().run()
    app.chat_input[0].set_value("Novo tema").run()
    assert not ask.call_args.kwargs["history"]
    app.radio[0].set_value("Criar publicação").run()
    app.chat_input[0].set_value("Post").run()
    assert not ask.call_args.kwargs["history"]
    app.multiselect[0].set_value([]).run()
    assert not app.session_state["history"]


def test_separate_evidence_panels(ui):
    app, _, _, ask = ui
    ask.return_value.sources.append(dict(number=2, title="Relatório 2", page=23,
                                         quotes=["Tributos"], url="https://www.gov.br/b.pdf"))
    enter(app)
    app.chat_input[0].set_value("Quais custos?").run()
    assert not app.exception
    assert len(app.expander) == 2
    for panel, page, excerpt in zip(app.expander, (12, 23), ("Frete", "Tributos")):
        assert f"Página {page}" in panel.label
        assert excerpt in panel.text[-1].value
        assert panel.get("link_button")[0].proto.url.endswith(f"#page={page}")


def test_table_from_previous_list_without_second_request(ui):
    import json
    from src.generation import verify

    app, _, docs, ask = ui
    doc = docs.data[0]["id"]
    hits = [dict(document_id=doc, chunk_id=str(i), document_title="Relatório 1",
                 page_number=i, source_url="https://www.gov.br/a.pdf", content="Trecho literal")
            for i in (16, 53)]
    blocks = [dict(text="Introdução", evidence=[dict(source=1, quote="Trecho literal")])]
    blocks.extend(dict(kind="bullet", label=f"Item {i}", text=f"Descrição {i}",
                       evidence=[dict(source=2, quote="Trecho literal")]) for i in range(8))
    prior = verify(json.dumps(dict(blocks=blocks)), hits)
    ask.return_value = prior
    enter(app)
    app.chat_input[0].set_value("Liste os componentes").run()
    db = app.session_state["db"]
    calls = reservations(db.rpc)
    app.chat_input[0].set_value("Organize esses componentes em uma tabela, explicando brevemente cada um.").run()
    assert not app.exception
    assert reservations(db.rpc) == calls
    ask.assert_called_once()
    table = app.session_state["history"][-1][1]
    assert table.markdown.count("| Item ") == 9
    assert table.markdown.count("#page=53") == 8
    assert len(table.sources) == 1 and table.sources[0]["number"] == 1
    assert "Introdução" not in table.text
    from src.generation import previous_table
    assert previous_table("Em tabela", [("Lista", prior)], []) is None
    assert previous_table("Em tabela com novos preços", [("Lista", prior)], [doc]) is None


def test_cache_reset(ui):
    app, _, _, ask = ui
    enter(app)
    for _ in range(2):
        app.chat_input[0].set_value("O pedágio entra no piso?").run()
    assert not app.exception and not app.error
    assert ask.call_count == reservations(app.session_state["db"].rpc) == 1
    assert any("recuperada desta conversa" in item.value for item in app.caption)
    next(b for b in app.button if b.label == "Nova conversa").click().run()
    app.chat_input[0].set_value("O pedágio entra no piso?").run()
    assert ask.call_count == 2


def test_local_commands(ui):
    app, _, _, ask = ui
    enter(app)
    for prompt in ("Olá!", "Ajuda", "Quais relatórios estão disponíveis?"):
        app.chat_input[0].set_value(prompt).run()
        assert not app.error and not app.exception
    assert "Relatório 1" in app.info[-1].value
    ask.assert_not_called()
    assert reservations(app.session_state["db"].rpc) == 0
    app.chat_input[0].set_value("Olá! O pedágio entra no piso?").run()
    ask.assert_called_once()


@pytest.mark.parametrize("prompt,status", [("E os variáveis?", "ok"), ("Piso?", "excerpts"),
                                            ("Piso?", "insufficient")])
def test_no_reuse_for_followup_or_failure(ui, prompt, status):
    app, _, _, ask = ui
    enter(app)
    ask.return_value.status = status
    for _ in range(2):
        app.chat_input[0].set_value(prompt).run()
    assert ask.call_count == 2


def test_groq_secret(ui):
    app, _, _, ask = ui
    app.secrets["GROQ_API_KEY"] = "mock-groq"
    enter(app)
    app.chat_input[0].set_value("Como funciona o piso?").run()
    assert ask.call_args.kwargs["groq_key"] == "mock-groq"
    assert any("Groq" in c.value for c in app.caption)


def test_quota_display(ui):
    app, _, _, ask = ui
    enter(app)
    rpc = app.session_state["db"].rpc
    remaining = 40

    def respond(name, params):
        nonlocal remaining
        if name == "reserve_chat":
            if remaining == 0:
                return mock_result(False)
            remaining -= 1
            return mock_result(True)
        assert name == "chat_remaining"
        return mock_result(remaining)

    def mock_result(value):
        result = Mock()
        result.execute.return_value.data = value
        return result

    rpc.side_effect = respond
    for prompt, expected in [("Olá", 40), ("Pedágio?", 39), ("Pedágio?", 39)]:
        app.chat_input[0].set_value(prompt).run()
        assert app.sidebar.metric[0].value == f"{expected} de 50"
    remaining = 0
    app.chat_input[0].set_value("Diesel?").run()
    assert app.sidebar.metric[0].value == "0 de 50" and app.warning
    ask.assert_called_once()


@pytest.mark.parametrize("status", ["excerpts", "insufficient", "unverified"])
def test_table_survives_failed_explanation(ui, status):
    import json
    from src.generation import verify
    from src.conversation import referenced_label
    from diagnostics.groq_benchmark import TABLE

    app, _, docs, ask = ui
    hit = dict(document_id=docs.data[0]["id"], chunk_id="1", document_title="Relatório 1",
               page_number=53, source_url="https://www.gov.br/a.pdf", content="Trecho literal")
    labels = [f"Item {i}" for i in range(7)] + ["Adicional de cargas perigosas"]
    blocks = [dict(kind="bullet", label=name, text=name,
                   evidence=[dict(source=1, quote="Trecho literal")]) for name in labels]
    prior = verify(json.dumps(dict(blocks=blocks)), [hit])
    ask.side_effect = [prior, Answer(status=status, text="Falha", sources=[])]
    enter(app)
    app.chat_input[0].set_value("Liste os componentes").run()
    app.chat_input[0].set_value(TABLE).run()
    assert not app.exception and ask.call_count == 2
    history = app.session_state["history"]
    table = history[-1][1]
    assert table.markdown.count("#page=53") == 8
    assert table.sources == prior.sources
    assert "novas explicações" in app.info[-1].value
    assert referenced_label("Explique melhor o último componente.", history) == labels[-1]


def test_answer_without_notice_on_display_and_rerun(ui):
    app, _, _, ask = ui
    legacy = Answer(status="ok", text="Resposta preservada", sources=[])
    del legacy.notice
    ask.return_value = legacy
    enter(app)
    app.chat_input[0].set_value("Quais os custos fixos?").run()
    assert not app.exception
    app.run()
    assert not app.exception
    assert any(t.value == legacy.text for t in app.text)
    ask.assert_called_once()


@pytest.mark.parametrize("prompt,expected", [
    ("Qual a amostra no RT 3?", [3]),
    ("No Relatório Técnico 2, explique os custos fixos.", [2]),
    ("Compare o RT 1 com o RT 3.", [1, 3]),
    ("Compare os relatórios técnicos 2 e 3.", [2, 3]),
    ("Qual é a regra de pedágio?", [1, 2, 3]),
    ("Compare os RTs 1 e 8.", []),
])
def test_scope_before_ranking(ui, prompt, expected):
    app, _, docs, ask = ui
    docs.data = [dict(id=str(uuid4()), title=f"Relatório Técnico {n} — Estudo") for n in range(1, 4)]
    enter(app)
    app.chat_input[0].set_value(prompt).run()
    assert not app.exception
    if expected:
        assert ask.call_args.args[3] == [docs.data[n-1]["id"] for n in expected]
    else:
        ask.assert_not_called()
        assert reservations(app.session_state["db"].rpc) == 0
        assert "fora da seleção" in app.info[-1].value
