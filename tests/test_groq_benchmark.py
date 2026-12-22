import json

import httpx
import pytest

from diagnostics import groq_benchmark as bench


@pytest.mark.parametrize("bad_quote", [False, True])
def test_groq_sample(bad_quote):
    def send(request):
        assert request.url.path == "/openai/v1/chat/completions"
        prompt = json.loads(json.loads(request.content)["messages"][1]["content"])
        assert len(prompt["sources"]) == 3 and prompt["question"] == bench.QUESTION
        quote = "inventado" if bad_quote else "Custo Fixo"
        raw = json.dumps(dict(blocks=[dict(kind="bullet", label=str(i), text="Exemplo",
                                          evidence=[dict(source=1, quote=quote)]) for i in range(8)]))
        return httpx.Response(200, json=dict(choices=[dict(message=dict(content=raw))],
                                             usage=dict(total_tokens=123)))
    with httpx.Client(base_url="https://example.org/openai/v1/", transport=httpx.MockTransport(send)) as c:
        result = bench.sample(c, bench.MODELS[0])
    assert result["total_tokens"] == 123
    assert result["passed"] == result["table"] == (not bad_quote)


def test_groq_errors_redacted():
    transport = httpx.MockTransport(lambda req: httpx.Response(429, text="confidencial"))
    with httpx.Client(base_url="https://example.org", transport=transport) as c:
        result = bench.sample(c, bench.MODELS[-1])
    assert result["http"] == 429 and not result["passed"]
    assert "confidencial" not in str(result)
