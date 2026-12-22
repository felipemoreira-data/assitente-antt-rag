"""Teste manual de geração com trechos públicos fixos do RT1."""
import json
import os
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from google import genai

from src.generation import ask
from src.ingestion import REPORTS


def select_model(models):
    names = {m.name for m in models if m.name and
             "hydrogen" in (m.name + " " + (m.display_name or "")).lower()
             and "generateContent" in (m.supported_actions or [])}
    print("Hydrogen compatível com generateContent:", sorted(names))
    if len(names) != 1:
        raise SystemExit("Não foi possível identificar um único Hydrogen.")
    return names.pop()


def run(ai):
    model = select_model(ai.models.list())
    texts = json.loads(Path(__file__).with_name("rt1.json").read_text())
    hits = [dict(document_id="rt1", chunk_id=str(i), document_title="Relatório Técnico 1",
                 page_number=53, source_url=REPORTS[1], content=text, chunk_index=i)
            for i, text in enumerate(texts)]
    question = ("Quais são os componentes dos custos fixos na metodologia proposta "
                "pelo Relatório Técnico 1? Apresente em tópicos.")
    start = monotonic()
    with patch("src.generation.retrieve", return_value=hits):
        result = ask(None, ai, question, ["rt1"], model=model)
    print("Duração em segundos:", round(monotonic() - start, 2),
          "resultado:", result.status, "itens:", len(result.bullets))
    if result.status != "ok":
        raise SystemExit("Resposta sem citações validadas.")
    print(json.dumps([b.label for b in result.bullets], ensure_ascii=False))
    if len(result.bullets) != 8 or not all(b.label for b in result.bullets):
        raise SystemExit("Esperados oito itens nomeados.")


if __name__ == "__main__":
    try:
        with genai.Client(api_key=os.environ["GEMINI_API_KEY"], vertexai=False,
                          http_options={"timeout": 60000}) as client:
            run(client)
    except Exception as exc:
        print("Falha:", type(exc).__name__, "HTTP:", getattr(exc, "code", None))
        raise SystemExit(1) from None
