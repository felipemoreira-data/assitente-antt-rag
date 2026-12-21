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


class DailyLimit(Exception):
    pass


class Budget:
    def __init__(self, db):
        self.db = db
        self.started = False

    def take(self, count):
        amount = self.db.rpc("reserve_embeddings", {"amount": count}).execute().data
        if not amount:
            raise DailyLimit
        if self.started:
            time.sleep(20)
        self.started = True
        return amount


def index(db, ai, model, record, pages, budget=None):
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
    budget = budget or Budget(db)
    pos = 0
    while pos < len(todo):
        batch = todo[pos:pos+16]
        batch = batch[:budget.take(len(batch))]
        embed(ai, batch, Path("data/embeddings"), model, DIM)
        db.table("chunks").insert([dict(r, document_id=doc["id"]) for r in batch]).execute()
        pos += len(batch)
        print("Trechos salvos", len(saved)+pos, "de", len(rows))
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
    if os.getenv("TRIGGER") == "schedule":
        ready = db.table("documents").select("source_url").eq("status", "ready").execute().data
        done = {row["source_url"] for row in ready}
        numbers = [n for n in numbers if REPORTS[n] not in done]
        if not numbers:
            print("Acervo completo. Nenhum download ou chamada ao Gemini.")
            return
    budget = Budget(db)
    provision(db.storage)
    with genai.Client(api_key=api, vertexai=False) as ai:
        for number in numbers:
            print("Relatório", number, "— download e extração")
            data = download(number)
            record, pages = prepare(number, data)
            print("Storage e cadastro")
            stage(db, record, data)
            print("Indexação")
            index(db, ai, model, record, pages, budget)


if __name__ == "__main__":
    try:
        main()
    except DailyLimit:
        print("Limite diário atingido. A próxima execução retomará os lotes pendentes.")
    except Exception as exc:
        code = getattr(exc, "code", None)
        status = code if isinstance(code, int) else ""
        raise SystemExit(f"Falha na etapa acima ({type(exc).__name__} {status}). "
                         "Confira configuração e cotas antes de retomar.") from None
