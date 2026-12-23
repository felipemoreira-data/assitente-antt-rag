"""Geração Groq. Sem acesso ao banco, com limite estimado por chamada."""
import json
import math
import re
from email.utils import parsedate_to_datetime
from time import time
from threading import Lock
from time import monotonic

import httpx

from .telemetry import logger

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


def output_limit(question, mode):
    simple = re.match(r"^(qual (?:é |foi )?(?:o |a )|quando |quanto |onde |o que é |[oa] )", question, re.I)
    detailed = re.search(r"compar|detalh|lista|tabela|tópico|explique|diferen| e |;|\n", question, re.I)
    if mode == "answer" and simple and not detailed and len(question) <= 100:
        return 1000
    return 2000


def retry_seconds(response):
    value = response.headers.get("Retry-After", "")
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(value).timestamp() - time()
        except (ValueError, TypeError, OverflowError, OSError):
            return 60
    return max(1, math.ceil(seconds)) if math.isfinite(seconds) else 60


def fit_context(system, question, recent, context, max_bytes=13500):
    # Aproximação para português. Reserva 2 mil tokens de saída e margem para o protocolo.
    # Mantém a ordem do ranking e apenas fontes inteiras com numeração contígua.
    for count in range(len(context), 0, -1):
        payload = json.dumps(dict(question=question, history=recent, sources=context[:count]),
                             ensure_ascii=False, separators=(",", ":"))
        if len((system + payload).encode("utf8")) <= max_bytes:
            return payload, count
    return None, 0


class TokenBudget:
    """Janela estimada por modelo neste processo. Não guarda chaves ou perguntas."""

    def __init__(self):
        self.lock = Lock()
        self.entries = {}
        self.paused = {}

    def reject(self, model, entry, delay):
        with self.lock:
            entry[1] = 0
            self.paused[model] = max(self.paused.get(model, 0), monotonic() + delay)

    def wait(self, model, estimate):
        with self.lock:
            now = monotonic()
            delay = self.paused.get(model, 0) - now
            active = self.entries.get(model, [])
            total = sum(tokens for _, tokens in active) + estimate
            for started, tokens in active:
                if total <= 8000:
                    break
                total -= tokens
                delay = max(delay, started + 60 - now)
            return max(0, math.ceil(delay))

    def reserve(self, model, estimate):
        with self.lock:
            now = monotonic()
            active = [entry for entry in self.entries.get(model, []) if now-entry[0] < 60]
            self.entries[model] = active
            available = max(0, 8000 - sum(entry[1] for entry in active))
            reason = ("pausa" if self.paused.get(model, 0) > now else
                      "saldo" if estimate > available else "permitida")
            logger().info("etapa=orcamento modelo=%s estimativa=%d saldo_local_antes=%d reserva=%s",
                          model if model in MODELS else "outro", estimate, available, reason)
            if reason != "permitida":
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


def complete(key, model, system, payload, timeout, max_output=2000):
    estimate = (len((system + payload).encode("utf8")) * 2 + 4) // 5 + max_output + 200
    entry = budget.reserve(model, estimate)
    if entry is None:
        raise BudgetExceeded(budget.wait(model, estimate))
    response = httpx.post(URL, headers={"Authorization": f"Bearer {key}"},
                          json=request_body(model, system, payload, max_output=max_output),
                          timeout=timeout, follow_redirects=False)
    if response.status_code == 429:
        budget.reject(model, entry, retry_seconds(response))
    response.raise_for_status()
    data = response.json()
    usage = data.get("usage") or {}
    tokens = usage.get("total_tokens")
    tokens = tokens if isinstance(tokens, int) else -1
    budget.settle(entry, tokens)
    choice = data["choices"][0]
    text = choice["message"]["content"]
    if not isinstance(text, str) or choice.get("finish_reason") == "length":
        raise ValueError("Resposta incompleta")
    return text, tokens
