"""Busca limitada aos documentos escolhidos na sessão autenticada."""
from uuid import UUID

from google.genai import types

from .indexing import validate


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
    return db.rpc("search_reports", dict(question=question, selected=ids,
                  model_name=model, query_embedding=vector)).execute().data
