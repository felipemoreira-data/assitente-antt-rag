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
    return db.rpc("search_context", dict(question=question, selected=ids,
                  model_name=model, query_embedding=vector)).execute().data


def prioritize_list(db, question, hits):
    """Mantenha junto o primeiro par de trechos de uma enumeração interrompida."""

    if not re.search(r"\b(componentes|elementos|itens|liste|enumere|tópicos|parcelas)\b", question, re.I):
        return hits
    marker = re.compile(r"^\s*(?:[ivxl]+|\d{1,2}|[a-z])\)", re.M | re.I)
    for head in hits:
        pos = head.get("chunk_index")
        text = head["content"].rstrip()
        if (head.get("content_type", "text") != "text" or not isinstance(pos, int)
                or len(marker.findall(text)) < 2 or text.endswith((".", "!", "?"))):
            continue
        page = head["page_number"]
        doc = head["document_id"]
        tail = next((h for h in hits if h["document_id"] == doc and h["page_number"] == page
                     and h.get("chunk_index") == pos + 1 and h.get("content_type", "text") == "text"), None)
        if tail is None:
            try:
                rows = (db.table("chunks").select("id,content").eq("document_id", doc)
                        .eq("page_number", page).eq("chunk_index", pos + 1)
                        .eq("content_type", "text").limit(1).execute().data)
            except (APIError, httpx.HTTPError):
                logging.getLogger(__name__).warning("etapa=continuacao resultado=indisponivel")
                return hits
            if not rows:
                return hits
            tail = dict(head, chunk_id=rows[0]["id"], content=rows[0]["content"], chunk_index=pos+1)
        return [head, tail] + [h for h in hits if h is not head and h is not tail][:10]
    return hits
