"""Comparação manual com dados públicos, sem acesso ao banco ou ao Streamlit."""
import json
import os
from pathlib import Path
from time import monotonic, sleep

import httpx

from src.generation import SYSTEM, MODES, Draft, normalize, previous_table, verify
from src.ingestion import REPORTS

MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")
QUESTION = ("Quais são os componentes dos custos fixos na metodologia proposta "
            "pelo Relatório Técnico 1? Apresente em tópicos.")
TABLE = "Organize esses componentes em uma tabela, explicando brevemente cada um."
TEXTS = json.loads(Path(__file__).with_name("rt1.json").read_text(encoding="utf8"))
HITS = [dict(document_id="rt1", chunk_id=str(i), document_title="Relatório Técnico 1",
             page_number=53, source_url=REPORTS[1], content=text, chunk_index=i)
        for i, text in enumerate(TEXTS)]


def payload(model):
    sources = [dict(source=i+1, title=h["document_title"], page=53, kind="text",
                    position=i, content=normalize(h["content"])) for i, h in enumerate(HITS)]
    system = SYSTEM + "\n" + MODES["answer"] + "\nResponda somente em JSON conforme este esquema: "
    messages = [
        dict(role="system", content=system + json.dumps(Draft.model_json_schema(), ensure_ascii=False)),
        dict(role="user", content=json.dumps(dict(question=QUESTION, history=[], sources=sources),
                                             ensure_ascii=False, separators=(",", ":")))]
    params = dict(model=model, messages=messages, temperature=0, max_completion_tokens=3000,
                  response_format={"type": "json_object"})
    if model.startswith("openai/gpt-oss-"):
        params["reasoning_effort"] = "low"
    return params


def sample(client, model):
    result = dict(model=model, passed=False)
    request = payload(model)
    start = monotonic()
    try:
        response = client.post("chat/completions", json=request)
        result.update(http=response.status_code, latency_ms=round((monotonic()-start)*1000))
        response.raise_for_status()
        body = response.json()
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            result[key] = body.get("usage", {}).get(key)
        answer = verify(body["choices"][0]["message"]["content"], HITS)
        table = previous_table(TABLE, [(QUESTION, answer)], ["rt1"])
        labels = [b.label for b in answer.bullets]
        result.update(status=answer.status, items=len(labels), table=bool(table and table.status == "ok"))
        if answer.status == "ok":
            # Apenas saída validada sobre o RT1 público para revisão qualitativa.
            result["markdown"] = answer.markdown
            result["passed"] = (len(set(labels)) == len(labels) == 8 and
                                all(labels) and result["table"])
    except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError, AttributeError) as exc:
        result["error"] = type(exc).__name__
        result.setdefault("latency_ms", round((monotonic()-start)*1000))
    return result


def run(client):
    try:
        catalog = client.get("models")
        catalog.raise_for_status()
        available = {item["id"] for item in catalog.json()["data"]}
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        raise SystemExit(f"Catálogo indisponível: {type(exc).__name__} "
                         f"HTTP {getattr(getattr(exc, 'response', None), 'status_code', '-')}") from None
    models = [m for m in MODELS if m in available]
    for model in MODELS:
        if model not in models:
            print(model, "ausente do catálogo")
    passed = 0
    for turn in range(2):
        if turn and models:
            sleep(65)
        for model in models:
            result = sample(client, model)
            print(json.dumps(dict(round=turn+1, **result), ensure_ascii=False), flush=True)
            passed += result["passed"]
            if result.get("http") in (401, 403):
                raise SystemExit("Verifique as permissões da chave.")
    print("Aprovações estruturais:", passed, "de", len(MODELS)*2, "planejadas")
    if passed != len(MODELS)*2:
        raise SystemExit("Comparação incompleta ou com falhas. Confira cada resultado.")


if __name__ == "__main__":
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        raise SystemExit("Configure GROQ_API_KEY no GitHub Actions.")
    with httpx.Client(base_url="https://api.groq.com/openai/v1/", timeout=45,
                      headers={"Authorization": f"Bearer {key}"}) as client:
        run(client)
