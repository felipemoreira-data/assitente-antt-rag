"""Geração Groq. Sem acesso ao banco, com limite estimado por chamada."""
import json
from threading import Lock
from time import monotonic

import httpx

MODELS = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b")
URL = "https://api.groq.com/openai/v1/chat/completions"


def request_body(model, system, payload, max_output=3000):
    params = dict(model=model, messages=[dict(role="system", content=system),
                                        dict(role="user", content=payload)],
                  temperature=0, max_completion_tokens=max_output,
                  response_format={"type": "json_object"})
    if model.startswith("openai/gpt-oss-"):
        params["reasoning_effort"] = "low"
    return params


def fit_context(system, question, recent, context):
    # Aproximação para português. Reserva 2 mil tokens de saída e margem para o protocolo.
    # Mantém a ordem do ranking e apenas fontes inteiras com numeração contígua.
    for count in range(len(context), 0, -1):
        payload = json.dumps(dict(question=question, history=recent, sources=context[:count]),
                             ensure_ascii=False, separators=(",", ":"))
        if len((system + payload).encode("utf8")) <= 13500:
            return payload, count
    return None, 0


class TokenBudget:
    """Janela estimada por modelo neste processo. Não guarda chaves ou perguntas."""

    def __init__(self):
        self.lock = Lock()
        self.entries = {}

    def reserve(self, model, estimate):
        with self.lock:
            now = monotonic()
            active = [entry for entry in self.entries.get(model, []) if now-entry[0] < 60]
            self.entries[model] = active
            if sum(entry[1] for entry in active) + estimate > 8000:
                return None
            entry = [now, estimate]
            active.append(entry)
            return entry

    def settle(self, entry, tokens):
        with self.lock:
            if tokens > 0:
                entry[1] = tokens


budget = TokenBudget()


class BudgetExceeded(Exception):
    pass


def complete(key, model, system, payload, timeout):
    estimate = (len((system + payload).encode("utf8")) * 2 + 4) // 5 + 2200
    entry = budget.reserve(model, estimate)
    if entry is None:
        raise BudgetExceeded
    response = httpx.post(URL, headers={"Authorization": f"Bearer {key}"},
                          json=request_body(model, system, payload, max_output=2000),
                          timeout=timeout, follow_redirects=False)
    response.raise_for_status()
    data = response.json()
    choice = data["choices"][0]
    text = choice["message"]["content"]
    if not isinstance(text, str) or choice.get("finish_reason") == "length":
        raise ValueError("Resposta incompleta")
    usage = data.get("usage") or {}
    tokens = usage.get("total_tokens")
    tokens = tokens if isinstance(tokens, int) else -1
    budget.settle(entry, tokens)
    return text, tokens
