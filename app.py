"""Interface interna para leitura dos relatórios públicos da ANTT."""
from src import telemetry
from time import monotonic
import os
from pathlib import Path

import streamlit as st
from dotenv import dotenv_values

from src.config import Settings
from src.retrieval import scoped_documents
from src.conversation import pdf_page, cached_answer, local_reply
from src.generation import Answer, ask, GenerationFailure, previous_table, TABLE_REQUEST, normalize

st.set_page_config(page_title="Consulta de fretes", page_icon=":material/local_shipping:",
                   layout="centered")
state = st.session_state
st.caption("TRANSPORTE RODOVIÁRIO   /   ESTUDOS DE FRETE")
st.title("Relatórios da ANTT")
st.caption("Consulta interna aos estudos da FEALQ/ESALQ-LOG/USP · Assistente não oficial")


def configuration():
    env = {**dotenv_values(".env"), **os.environ}
    try:
        env.update(st.secrets.to_dict())
    except FileNotFoundError:
        pass
    config = Settings.read(env)
    model = env.get("GEMINI_GENERATION_MODEL", "").strip()
    dim = int(env.get("EMBEDDING_DIM", 768))
    if not model or dim < 1:
        raise ValueError
    return config, model, env.get("GEMINI_EMBEDDING_MODEL") or None, dim, env.get("GROQ_API_KEY", "").strip()


def login(settings):
    with st.container(border=True):
        st.subheader("Acesso da equipe")
        st.write("Entre para consultar os relatórios e conferir as páginas citadas.")
        with st.form("login", clear_on_submit=True):
            email = st.text_input("E-mail da equipe")
            password = st.text_input("Senha", type="password")
            submit = st.form_submit_button("Entrar", type="primary")
        if submit:
            try:
                db = settings.database()
                auth = db.auth.sign_in_with_password({"email": email.strip(), "password": password})
                if not auth.session or auth.user.app_metadata.get("antt_reader") is not True:
                    db.auth.sign_out({"scope": "local"})
                    st.error("Esta conta não tem acesso ao acervo.")
                    return
            except Exception:
                st.error("Não foi possível entrar. Confira seus dados ou tente mais tarde.")
                return
            state.db = db
            st.rerun()


def logout():
    try:
        state.db.auth.sign_out({"scope": "local"})
    except Exception:
        pass
    state.clear()


def show_answer(result):
    with st.chat_message("assistant"):
        if result.status not in ("ok", "excerpts"):
            st.info(result.text)
            return
        if notice := getattr(result, "notice", ""):
            st.info(notice)
        excerpts = result.status == "excerpts"
        if excerpts:
            st.warning(result.text)
            if extract := getattr(result, "extract", ""):
                st.caption("Passagem relacionada · evidência parcial")
                st.text(extract)
        elif result.markdown:
            st.markdown(result.markdown)
        else:
            st.text(result.text)
        if not result.sources:
            return
        st.caption("Evidências" if excerpts else "Abra uma referência para conferir o trecho citado.")
        for src in result.sources:
            with st.expander(f"Fonte {src['number']} · {src['title']} · Página {src['page']}",
                             expanded=excerpts and src["number"] == 1):
                st.text(f"Página {src['page']}")
                for quote in src["quotes"]:
                    st.text(f"“{quote}”")
                url = pdf_page(src)
                if url:
                    st.link_button("Abrir página no PDF", url)


def show_balance(slot):
    try:
        remaining = state.db.rpc("chat_remaining", {}).execute().data
    except Exception:
        remaining = None
    if type(remaining) is int and 0 <= remaining <= 50:
        slot.metric("Consultas restantes hoje", f"{remaining} de 50")
    else:
        slot.caption("Saldo temporariamente indisponível.")
    return remaining


def main():
    try:
        settings, model, embedding, dim, groq_key = configuration()
    except (ValueError, TypeError, AttributeError):
        st.warning("Configuração incompleta. Confira as chaves e o modelo de geração no servidor.")
        return
    if "db" not in state:
        login(settings)
        return
    st.sidebar.image(str(Path(__file__).parent / "assets" / "antt.png"), width="stretch")
    st.sidebar.button("Sair", on_click=logout)
    try:
        docs = (state.db.table("documents").select("id,title")
                .eq("status", "ready").order("title").execute().data)
    except Exception:
        st.error("Não foi possível consultar o acervo. Tente novamente ou entre outra vez.")
        return
    if not docs:
        state.pop("history", None)
        st.info("Nenhum relatório disponível para esta conta. Verifique a indexação e o acesso.")
        return
    titles = {d["id"]: d["title"] for d in docs}
    with st.sidebar:
        balance = st.empty()
        st.caption("Renovação à meia-noite de Brasília. Cache e comandos locais não consomem cota.")
        st.subheader("Acervo")
        selected = st.multiselect("Relatórios", list(titles), default=list(titles),
                                  format_func=titles.get)
        st.caption(f"{len(selected)} de {len(docs)} selecionados")
        mode = st.radio("Atividade", ["Perguntar", "Criar publicação"])
        if st.button("Nova conversa", icon=":material/add:"):
            state.history = []
        st.caption("A troca de atividade ou de relatórios limpa a conversa.")
    scope = (tuple(sorted(selected)), mode, model, embedding, dim, bool(groq_key))
    if state.get("scope") != scope:
        state.history = []
        state.scope = scope
    post = mode == "Criar publicação"
    st.subheader("Rascunho para redes sociais" if post else "Consulte os estudos")
    if not selected:
        show_balance(balance)
        st.info("Selecione ao menos um relatório na barra lateral.")
        return
    providers = "Groq e Gemini" if groq_key else "Gemini"
    st.caption(f"{providers} podem receber sua pergunta, trechos e até três trocas recentes. "
               "Evite dados confidenciais.")
    if not state.history:
        with st.container(border=True):
            st.caption("EXEMPLO DE PEDIDO" if post else "EXEMPLO DE PERGUNTA")
            st.write("Crie um post explicando o papel do diesel no custo do frete." if post
                     else "Quais custos fixos entram no cálculo do piso mínimo de frete?")
    for prompt, answer in state.history:
        with st.chat_message("user"):
            st.text(prompt)
        show_answer(answer)
    question = st.chat_input("Descreva o tema e o público" if post else "Pergunte aos relatórios",
                             max_chars=2000)
    if not question or not question.strip():
        show_balance(balance)
        return
    with st.chat_message("user"):
        st.text(question)
    started = monotonic()
    route = "local"
    outcome = "erro"
    progress = st.empty()
    token = telemetry.begin()
    try:
        telemetry.logger().info("etapa=inicio groq_configurado=%s gemini=%s",
                                bool(groq_key), telemetry.gemini_name(model))
        reply = None if post else local_reply(question, titles, selected)
        result = Answer(status="local", text=reply, sources=[]) if reply else None
        backup = None
        if not post and result is None:
            result = previous_table(question, state.history, selected)
            if result is None and TABLE_REQUEST.fullmatch(normalize(question)):
                backup = previous_table("Em tabela", state.history, selected)
            elif result is None:
                route = "cache"
                result = cached_answer(question, state.history)
        documents = selected if post else scoped_documents(question, selected, titles)
        if result is None and not documents:
            route = "local"
            result = Answer(status="local", sources=[], text=(
                "Um ou mais relatórios citados estão fora da seleção. "
                "Confira o acervo na barra lateral e selecione todos os relatórios da pergunta."))
        if result is None:
            route = "rag"
            allowed = state.db.rpc("reserve_chat", {}).execute().data
            remaining = show_balance(balance)
            if allowed is not True:
                outcome = "limite"
                st.warning("Cota de 50 consultas esgotada. Renovação à meia-noite de Brasília."
                           if remaining == 0 and type(remaining) is int else
                           "Consulta não autorizada. Verifique seu acesso ou tente entrar novamente.")
                return
            progress.caption("Buscando evidências nos relatórios…")
            with settings.ai() as ai:
                result = ask(state.db, ai, question, documents, model=model, history=tuple(state.history[-3:]),
                             embedding_model=embedding, dim=dim, mode="post" if post else "answer",
                             progress=progress.caption, groq_key=groq_key)
        else:
            show_balance(balance)
        if result.status != "ok" and backup is not None and backup.status == "ok":
            route = "tabela_recuperada"
            result = backup.model_copy(update={"notice": (
                "Organizei a lista anterior com as fontes originais. "
                "Não consegui acrescentar novas explicações.")})
        outcome = "ajuda" if reply else result.status
    except GenerationFailure as exc:
        st.error(str(exc))
        return
    except Exception:
        st.error("Consulta interrompida. Tente novamente em instantes.")
        return
    finally:
        log = telemetry.logger()
        telemetry.end(token)
        log.info(
            "etapa=consulta rota=%s resultado=%s duracao_ms=%d",
            route, outcome, round((monotonic()-started)*1000))
        progress.empty()
    if route == "cache":
        st.caption("Resposta recuperada desta conversa.")
    state.history = (state.history + [(question, result)])[-20:]
    show_answer(result)


main()
