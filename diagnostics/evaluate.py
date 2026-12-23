"""Avaliação isolada. Não importa Streamlit nem reserva consultas de usuários."""
import argparse
import json
import math
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

from google import genai
from supabase import create_client
from postgrest.exceptions import APIError

from src import generation as gen
from src.retrieval import report_numbers, scoped_documents

ROOT = Path(__file__).parent / "quality"
MODEL = "gemini-embedding-001"


def cases(split):
    for i, line in enumerate((ROOT / f"{split}.psv").read_text(encoding="utf8").splitlines(), 1):
        group, kind, refs, question, rubric, numbers = line.split("|")
        yield dict(id=i, group=group, kind=kind, refs=refs.split(","), question=question,
                   rubric=rubric, numbers=numbers.split())


def numeric_flags(text, expected):
    # Sinal para revisão, nunca uma avaliação de veracidade.
    clean = re.sub(r"\[\d+\]", "", text)
    values = {float(v.replace(".", "").replace(",", "."))
              for v in re.findall(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?", clean)}
    return [n for n in expected if float(n) not in values]


def coverage(row, pages):
    if row["kind"] == "ausente" or pages is None:
        return None
    return set(row["refs"]).issubset(pages)


def summary(results):
    stats = {"cases": len(results)}
    for field in ("retrieved", "cited"):
        measured = [r[field] for r in results if r.get(field) is not None]
        stats[field] = [sum(measured), len(measured)]
    stats["errors"] = sum(r["status"] in ("error", "excerpts", "unverified") for r in results)
    times = sorted(r["ms"] for r in results if r.get("ms") is not None)
    if times:
        for p in (50, 95):
            stats[f"p{p}_ms"] = times[math.ceil(p * len(times) / 100)-1]
    return stats


def evaluate(row, mode, db, ai, titles, history):
    q = row["question"]
    docs = scoped_documents(q, list(titles), titles)
    if not docs:
        raise ValueError("Acervo incompleto")
    pages = None

    def page(doc, n):
        return f"{next(iter(report_numbers(titles[doc])))}:{n}"

    validated = []
    verify = gen.verify

    def trace_validation(raw, hits):
        result = verify(raw, hits)
        validated.append(dict(status=result.status, pages=[
            page(h["document_id"], h["page_number"]) for h in hits]))
        return result

    original = gen.retrieve

    def capture(*args, **kwargs):
        nonlocal pages
        hits = original(*args, **kwargs)
        pages = [page(h["document_id"], h["page_number"]) for h in hits]
        return hits

    if mode != "full":
        capture(db, q, docs, ai=ai, model=MODEL)
        return dict(status="search", pages=pages, retrieved=coverage(row, pages))
    answer = gen.previous_table(q, history, docs)
    if answer is None:
        with patch.object(gen, "retrieve", capture), patch.object(gen, "verify", trace_validation):
            answer = gen.ask(db, ai, q, docs, model=os.environ["GEMINI_GENERATION_MODEL"],
                             embedding_model=MODEL, groq_key=os.environ["GROQ_API_KEY"],
                             history=tuple(history[-3:]))
    history.append((q, answer))
    citations = [page(s["document_id"], s["page"]) for s in answer.sources] if answer.status == "ok" else []
    return dict(status=answer.status, pages=pages, retrieved=coverage(row, pages),
                validation=validated, markdown=answer.markdown,
                cited=coverage(row, citations), citations=citations, answer=answer.text,
                quotes=[s["quotes"] for s in answer.sources] if answer.status == "ok" else [],
                missing_numbers=numeric_flags(answer.text, row["numbers"]),
                notice=getattr(answer, "notice", ""), table="| --- |" in answer.markdown)


def check_search(db, titles):
    """Testar as duas funções encadeadas sem solicitar embeddings."""
    try:
        gen.retrieve(db, "transporte", [next(iter(titles))], model=MODEL)
    except APIError as exc:
        code = str(exc.code)
        safe = code if re.fullmatch(r"[A-Z0-9]{5,10}", code) else "APIError"
        raise SystemExit(f"Busca indisponível antes da avaliação ({safe}). Confira a migração 009.") from None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["lexical", "hybrid", "full"], default="lexical")
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    parser.add_argument("--group")
    args = parser.parse_args()
    rows = [r for r in cases(args.split) if not args.group or r["group"] == args.group]
    if not rows:
        parser.error("Grupo inexistente")
    if args.mode == "full" and not all(os.getenv(k, "").strip() for k in ("GROQ_API_KEY", "GEMINI_GENERATION_MODEL")):
        parser.error("Configure o modelo de geração e a chave da Groq")
    if args.mode == "full" and not args.group:
        parser.error("Escolha um grupo por execução para limitar o uso das APIs")
    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"])
    docs = db.table("documents").select("id,title").eq("status", "ready").execute().data
    titles = {d["id"]: d["title"] for d in docs}
    if {n for t in titles.values() for n in report_numbers(t)} != set(range(1, 9)):
        raise ValueError("Confira o acervo antes de medir")
    check_search(db, titles)
    ai = None
    if args.mode != "lexical":
        ai = genai.Client(api_key=os.environ["GEMINI_API_KEY"], vertexai=False,
                          http_options={"timeout": 60000})
    results, history = [], defaultdict(list)
    for row in rows:
        turns = history[row["group"]]
        if row["kind"] == "memoria" and (not turns or turns[-1][1].status != "ok"):
            results.append(dict(**row, status="skipped" if args.mode != "full" else "blocked"))
            continue
        if results and args.mode != "lexical":
            time.sleep(10 if args.mode == "full" else 1)
        start = time.monotonic()
        try:
            result = evaluate(row, args.mode, db, ai, titles, turns)
        except Exception as exc:
            turns.clear()
            result = dict(status="error", error=type(exc).__name__)
        results.append(dict(**row, **result, ms=round(1000*(time.monotonic()-start))))
        if result["status"] == "error":
            print(f"Interrompido no caso {row['id']} ({result['error']}).")
            break
    stats = summary(results)
    report = dict(mode=args.mode, split=args.split, commit=os.getenv("GITHUB_SHA"), stats=stats, results=results)
    Path("evaluation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(stats)
    if stats["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
