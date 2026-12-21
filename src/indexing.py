"""Índice textual independente da análise visual."""
import argparse
import hashlib
import json
import math
import os
import re
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from supabase import create_client


def split(text, size=600, overlap=100):
    # Aproximação local. Mantém offsets de caracteres e evita cortar números usuais.
    if not 0 <= overlap < size:
        raise ValueError("Sobreposição inválida")
    tokens = list(re.finditer(r"\w{1,4}|[^\w\s]|\s{1,12}", text))
    start = 0
    while start < len(tokens):
        end = min(start + size, len(tokens))
        if end < len(tokens):
            for i in range(end, max(start + overlap, end - size // 4), -1):
                if tokens[i-1].group().isspace():
                    end = i
                    break
        part = text[tokens[start].start():tokens[end-1].end()].strip()
        if part:
            yield part
        if end == len(tokens):
            break
        start = end - overlap


def chunks(pages):
    for page in pages:
        sources = [("text", page["text"], {})]
        for number, table in enumerate(page["tables"], 1):
            lines = [" | ".join((cell or "").replace("\n", " ") for cell in row)
                     for row in table["rows"]]
            if lines:
                sources.append(("table", "\n".join(lines),
                                {"table": number, "header": lines[0], "bbox": table["bbox"]}))
        index = 0
        for kind, text, meta in sources:
            for part in split(text, overlap=0 if kind == "table" else 100):
                if kind == "table" and not part.startswith(meta["header"]):
                    part = meta["header"][:300] + "\n" + part
                yield dict(page_number=page["page_number"], chunk_index=index,
                           content_type=kind, content=part, metadata=meta)
                index += 1


def validate(vector, dim):
    if (not vector or len(vector) != dim or not all(math.isfinite(v) for v in vector)
            or not any(vector)):
        raise ValueError("Embedding inválido")
    return vector


def embed(client, rows, cache, model, dim):
    cache.mkdir(parents=True, exist_ok=True)
    paths = [cache / (hashlib.sha256(json.dumps([model, dim, r["content"]]).encode()).hexdigest()
                      + ".json") for r in rows]
    missing = {p: r["content"] for p, r in zip(paths, rows) if not p.exists()}
    keys = list(missing)
    for pos in range(0, len(keys), 16):
        batch = keys[pos:pos+16]
        for attempt in range(4):
            try:
                response = client.models.embed_content(
                    model=model, contents=[missing[p] for p in batch],
                    config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT",
                                                    output_dimensionality=dim))
                break
            except errors.APIError as error:
                if attempt == 3 or error.code not in (429, 500, 502, 503, 504):
                    raise
                if error.code == 429:
                    delay = (65, 90, 120)[attempt]
                    print(f"Limite Gemini (429). Retomando em {delay} s.")
                else:
                    delay = 2 ** (attempt + 1)
                time.sleep(delay)
        if not response.embeddings or len(response.embeddings) != len(batch):
            raise ValueError("Lote incompleto")
        for path, obj in zip(batch, response.embeddings):
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(validate(obj.values, dim)))
            temp.replace(path)
    for row, path in zip(rows, paths):
        row.update(embedding_model=model, embedding=validate(json.loads(path.read_text()), dim))


def publish(db, digest, rows):
    doc = db.table("documents").select("id,status").eq("file_hash", digest).single().execute().data
    if doc["status"] == "ready":
        return
    if doc["status"] != "pending" or not rows:
        raise ValueError("Documento indisponível")
    for pos in range(0, len(rows), 40):
        batch = [dict(row, document_id=doc["id"]) for row in rows[pos:pos+40]]
        db.table("chunks").upsert(batch, on_conflict="document_id,page_number,chunk_index").execute()
    db.rpc("publish_text", {"target": doc["id"], "expected": len(rows)}).execute()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path, nargs="+")
    parser.add_argument("--embed", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    load_dotenv(".env")
    if args.publish and not args.embed:
        parser.error("--publish requer --embed")
    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"]) if args.publish else None
    for folder in args.folder:
        pages = json.loads((folder / "pages-v1.json").read_text(encoding="utf8"))
        rows = list(chunks(pages))
        if not rows or [p["page_number"] for p in pages] != list(range(1, len(pages)+1)):
            raise ValueError("Páginas inválidas")
        (folder / "chunks.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")
        print(folder.name[:8], len(pages), len(rows), sum(r["content_type"]=="table" for r in rows))
        if args.embed:
            with genai.Client(api_key=os.environ["GEMINI_API_KEY"], vertexai=False) as ai:
                embed(ai, rows, folder.parent / "embeddings", os.environ["GEMINI_EMBEDDING_MODEL"],
                      int(os.getenv("EMBEDDING_DIM", "768")))
        if args.publish:
            publish(db, folder.name, rows)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Indexação interrompida ({type(error).__name__}). Confira dados e configuração.") from None
