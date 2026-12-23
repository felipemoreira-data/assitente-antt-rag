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


def passage(text, terms, numeric):
    """Escolhe uma janela literal de frases completas, sem concatenar cortes."""
    sentences = re.split(r'(?<=[.!?]) (?=[A-ZÁÉÍÓÚÃÕÇ0-9])', text)
    if len(re.findall(r"(?<!\w)(?:[ivxl]+|[a-z]|\d{1,2})\)\s", text, re.I)) >= 2:
        return text
    if len(text) <= 480 or len(sentences) == 1:
        return text

    def score(sentence):
        matches = terms.intersection(re.findall(r"\w+", sentence.casefold()))
        return len(matches) + int(numeric and bool(re.search(r"\d", sentence)))

    center = max(range(len(sentences)), key=lambda i: score(sentences[i]))
    start = end = center
    for i in (center - 1, center + 1):
        if 0 <= i < len(sentences):
            a, b = min(i, start), max(i, end)
            if len(" ".join(sentences[a:b+1])) <= 560:
                start, end = a, b
    return " ".join(sentences[start:end+1])


def fit_context(system, question, recent, context, max_bytes, previous=None):
    """Retorna o JSON e os índices originais, na ordem apresentada ao modelo."""
    def encode(indices, items):
        sources = [dict(items[i], source=n) for n, i in enumerate(indices, 1)]
        return json.dumps(dict(question=question, history=recent, sources=sources),
                          ensure_ascii=False, separators=(",", ":"))

    def fits(payload):
        return len((system + payload).encode("utf8")) <= max_bytes

    indices = list(range(len(context)))
    full = encode(indices, context)
    if fits(full):
        return full, indices
    terms = set(re.findall(r"\w{4,}", question.casefold()))
    terms -= {"qual", "quais", "como", "para", "sobre", "relatório", "técnico", "segundo"}
    numeric = bool(re.search(r"percent|quant|total|valor|número|amostra|período|taxa|%", question, re.I))
    items = list(context)
    if previous is None:
        # Preservar o primeiro resultado e tabelas. Comprimir apenas texto corrido.
        for i in indices[1:]:
            item = context[i]
            if item["kind"] == "text":
                items[i] = dict(item, content=passage(item["content"], terms, numeric))

    def priority(i):
        text = items[i]["content"]
        overlap = len(terms.intersection(re.findall(r"\w+", text.casefold())))
        number = numeric and bool(re.search(r"\d+(?:[.,]\d+)?\s*%", text))
        item = items[i]
        adjacent = any(
            item["title"] == prev["title"] and (
                (item["page"] == prev["page"] + 1 and item.get("position") == 0) or
                (item["page"] == prev["page"] and prev.get("position") is not None
                 and item.get("position") == prev["position"] + 1))
            for prev in items[:min(i, 2)])
        # Proteger as duas primeiras posições do ranking e comparações entre documentos.
        return (previous is not None and i not in previous, i < 2,
                2 * min(3, overlap) + 2 * number + adjacent - i / 2)

    chosen = []
    for i in sorted(indices, key=priority, reverse=True):
        if items[i]["content"] and fits(encode(chosen + [i], items)):
            chosen.append(i)
    chosen.sort()
    if not chosen:
        return None, []
    # Reinvestir o espaço livre nas fontes originais de maior prioridade.
    for i in chosen:
        short = items[i]
        if short != context[i]:
            items[i] = context[i]
            if not fits(encode(chosen, items)):
                items[i] = short
    return encode(chosen, items), chosen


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

    def available(self, model):
        with self.lock:
            now = monotonic()
            used = sum(n for t, n in self.entries.get(model, []) if now - t < 60)
            return max(0, 8000 - used)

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
