"""Busca limitada aos documentos escolhidos na sessão autenticada."""
import logging
import re
from uuid import UUID

import httpx
from postgrest.exceptions import APIError

from google.genai import types

from .vectors import validate


def retrieve(db, question, documents, *, ai=None, model=None, dim=768):
    question = question.strip()
    ids = sorted({str(UUID(str(doc))) for doc in documents})
    if not ids or not question:
        return []
    if len(question) > 2000:
        raise ValueError("Limite de 2.000 caracteres por pergunta")
    vector = None
    if ai is not None:
        if not model:
            raise ValueError("Configure GEMINI_EMBEDDING_MODEL")
        result = ai.models.embed_content(
            model=model, contents=question,
            config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY",
                                           output_dimensionality=dim))
        if not result.embeddings or len(result.embeddings) != 1:
            raise ValueError("Embedding da consulta indisponível")
        vector = validate(result.embeddings[0].values, dim)
    return db.rpc("ranked_context", dict(question=_REPORT.sub("", question).strip() or question,
                  selected=ids, balance_docs=len(ids) > 1 and len(report_numbers(question)) > 1,
                  model_name=model, query_embedding=vector)).execute().data


def prioritize_list(db, question, hits):
    """Mantenha junto o primeiro par de trechos de uma enumeração interrompida."""

    if not re.search(r"\b(componentes|elementos|itens|liste|enumere|tópicos|parcelas)\b", question, re.I):
        return hits
    marker = re.compile(r"^\s*(?:[ivxl]+|\d{1,2}|[a-z])\)", re.M | re.I)
    requested = report_numbers(question)
    for head in hits:
        if requested and not requested.intersection(report_numbers(head["document_title"])):
            continue
        pos = head.get("chunk_index")
        text = head["content"].rstrip()
        marks = marker.findall(text)
        if (head.get("content_type", "text") != "text" or not isinstance(pos, int)
                or len(marks) < 2):
            continue
        # A busca pode ter trazido apenas o fim da lista.
        backwards = pos > 0 and marks[0].strip().lower() not in {"1)", "a)", "i)"}
        if not backwards and text.endswith((".", "!", "?")):
            continue
        target = pos - 1 if backwards else pos + 1
        page = head["page_number"]
        doc = head["document_id"]
        tail = next((h for h in hits if h["document_id"] == doc and h["page_number"] == page
                     and h.get("chunk_index") == target and h.get("content_type", "text") == "text"), None)
        if tail is None:
            try:
                rows = (db.table("chunks").select("id,content").eq("document_id", doc)
                        .eq("page_number", page).eq("chunk_index", target)
                        .eq("content_type", "text").limit(1).execute().data)
            except (APIError, httpx.HTTPError):
                logging.getLogger(__name__).warning("etapa=continuacao resultado=indisponivel")
                return hits
            if not rows:
                return hits
            tail = dict(head, chunk_id=rows[0]["id"], content=rows[0]["content"], chunk_index=target)
        if backwards:
            if not marker.search(tail["content"]):
                continue
            head, tail = tail, head
        return [head, tail] + [h for h in hits if h is not head and h is not tail][:10]
    return hits


_REPORT = re.compile(r"\b(?:relatórios?(?: técnicos?)?|rts?)\s*(?:n[º°.]?\s*)?(\d+(?:(?:,\s*| e )\d+)*)\b", re.I)
_PROJECT = 'PROJETO: REVISÃO DE METODOLOGIA DE DEFINIÇÃO, MONITORAMENTO E ATUALIZAÇÃO DE DADOS E INFORMAÇÕES COM VISTAS À IMPLEMENTAÇÃO DA POLÍTICA NACIONAL DE PISOS MÍNIMOS DO TRANSPORTE RODOVIÁRIO DE CARGAS E À ADEQUAÇÃO DA TABELA DE FRETES '


def compact_header(question, content):
    """Remove apenas o prefixo institucional conhecido. Conserva grupo, produto e data."""
    if re.search(r"projeto|título|cabeçalho|objeto do estudo", question, re.I):
        return content
    return content.removeprefix(_PROJECT)


def report_numbers(question):
    return {int(n) for group in _REPORT.findall(question) for n in re.findall(r"\d+", group)}


def rank_context(question, hits):
    """Reordena os candidatos, mantendo a ordem da busca híbrida nos empates."""
    requested = report_numbers(question)
    references = set(re.findall(r"\b\d[\d.]+/\d{4}\b|\b[A-Z]{2,8}\b", question)) - {"RT", "ANTT"}
    terms = set(re.findall(r"\w{5,}", _REPORT.sub("", question).casefold()))
    terms -= {"quais", "sobre", "liste", "explique", "compare", "tópicos", "apresente"}

    def score(hit):
        title = _REPORT.search(hit["document_title"])
        target = bool(title and int(title[1]) in requested)
        text = hit["content"]
        index = len(re.findall(r"\.{5,}\s*\d+", text)) >= 2
        exact = len(references.intersection(re.findall(r"\b\d[\d.]+/\d{4}\b|\b[A-Z]{2,8}\b", text)))
        matches = len(terms.intersection(re.findall(r"\w+", text.casefold())))
        return target, not index, exact, min(matches, 3)

    ordered = sorted(hits, key=score, reverse=True)
    if len(requested) > 1 or re.search(r"\b(compar\w*|diferenças?|entre os relatórios)\b", question, re.I):
        seen, first, rest = set(), [], []
        for hit in ordered:
            doc = hit["document_id"]
            (rest if doc in seen else first).append(hit)
            seen.add(doc)
        return first + rest
    return ordered


def item_context(db, label, documents, hits):
    """Complementa o ranking híbrido com termos obrigatórios do item citado."""
    words = re.findall(r"[^\W\d_]+", re.sub(r"\([^()]*\)", "", label))
    terms = " ".join(w for w in words if len(w) > 2 and w.lower() not in {"dos", "das"})
    if not db or not documents or len(terms.split()) < 2:
        return hits
    try:
        rows = (db.table("chunks")
                .select("chunk_id:id,document_id,page_number,chunk_index,content_type,content,documents(title,source_url)")
                .in_("document_id", list(documents)).eq("content_type", "text")
                .filter("search_vector", "plfts(portuguese)", terms)
                .order("page_number").limit(12).execute().data)
    except (APIError, httpx.HTTPError):
        logging.getLogger(__name__).warning("etapa=busca_item resultado=indisponivel")
        return hits
    if not rows:
        return hits
    definitions = re.compile(r"\b(?:equivale|corresponde|representa|consiste|entende-se|define-se|refere-se|compreende)\b", re.I)
    matches = []
    for row in rows:
        doc = row.get("documents")
        if doc and row["document_id"] in documents:
            matches.append(dict(row, document_title=doc["title"], source_url=doc["source_url"]))
    if not matches:
        return hits
    matches.sort(key=lambda h: bool(definitions.search(h["content"])), reverse=True)
    # Manter os resultados da busca híbrida que tratam do componente, sem
    # preencher o contexto com trechos que só compartilham o tema geral.
    stems = {w.casefold().rstrip("s") for w in terms.split()}
    related = [h for h in hits if stems <= {
        w.casefold().rstrip("s") for w in re.findall(r"\w+", h["content"])}]
    return matches + related


def scoped_documents(question, selected, titles):
    """Filtra antes do ranking. A seleção da sessão é sempre o limite de acesso."""
    requested = report_numbers(question)
    if not requested:
        return selected
    matched = []
    covered = set()
    for doc in selected:
        numbers = requested.intersection(report_numbers(titles[doc]))
        if numbers:
            matched.append(doc)
            covered.update(numbers)
    return matched if covered == requested else []
