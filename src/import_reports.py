"""Ingestão manual por lotes com retomada a partir do PostgreSQL."""
import os
import re
import time
from pathlib import Path

from google import genai
from supabase import create_client

from .buckets import provision
from .indexing import chunks, embed
from .ingestion import REPORTS, download, prepare, stage

DIM = 768


def key(row):
    return row["page_number"], row["chunk_index"]


def remaining(rows, saved, model):
    expected = {key(r): r for r in rows}
    for old in saved:
        row = expected.pop(key(old), None)
        if (not row or old["embedding_model"] != model or old["embedding_dim"] != DIM
                or any(old[k] != row[k] for k in ("content", "content_type", "metadata"))):
            raise ValueError("Índice parcial incompatível")
    return list(expected.values())


def index(db, ai, model, record, pages):
    doc = (db.table("documents").select("id,status").eq("file_hash", record["file_hash"])
           .single().execute().data)
    if doc["status"] == "ready":
        print("Já publicado. Nenhuma chamada de embeddings.")
        return
    if doc["status"] != "pending":
        raise ValueError("Estado incompatível")
    rows = list(chunks(pages))
    if not rows or len(pages) != record["total_pages"]:
        raise ValueError("Extração incompleta")
    saved = []
    while True:
        part = (db.table("chunks").select("page_number,chunk_index,content,content_type,"
                                          "metadata,embedding_model,embedding_dim")
                .eq("document_id", doc["id"]).order("page_number").order("chunk_index")
                .range(len(saved), len(saved)+99).execute().data)
        if not part:
            break
        saved.extend(part)
    todo = remaining(rows, saved, model)
    print("Trechos salvos", len(saved), "de", len(rows))
    for pos in range(0, len(todo), 16):
        batch = todo[pos:pos+16]
        if pos:
            time.sleep(12)
        embed(ai, batch, Path("data/embeddings"), model, DIM)
        db.table("chunks").insert([dict(r, document_id=doc["id"]) for r in batch]).execute()
        print("Trechos salvos", len(saved)+pos+len(batch), "de", len(rows))
    db.rpc("publish_text", {"target": doc["id"], "expected": len(rows)}).execute()
    print("Publicado")


def main():
    names = ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "GEMINI_API_KEY",
             "GEMINI_EMBEDDING_MODEL", "REPORT")
    missing = [k for k in names if not os.getenv(k, "").strip()]
    if missing:
        raise SystemExit("Configure " + ", ".join(missing))
    url, secret, api, model, report = [os.environ[k].strip() for k in names]
    if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co/?", url):
        raise SystemExit("Confira SUPABASE_URL")
    if not secret.startswith("sb_secret_") or not re.fullmatch(r"[a-zA-Z0-9._-]+", model):
        raise SystemExit("Confira a chave administrativa ou o nome do modelo")
    numbers = list(REPORTS) if report == "todos" else [int(report)]
    db = create_client(url, secret)
    provision(db.storage)
    with genai.Client(api_key=api, vertexai=False) as ai:
        for number in numbers:
            print("Relatório", number, "— download e extração")
            data = download(number)
            record, pages = prepare(number, data)
            print("Storage e cadastro")
            stage(db, record, data)
            print("Indexação")
            index(db, ai, model, record, pages)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        code = getattr(exc, "code", None)
        status = code if isinstance(code, int) else ""
        raise SystemExit(f"Falha na etapa acima ({type(exc).__name__} {status}). "
                         "Confira configuração e cotas antes de retomar.") from None
