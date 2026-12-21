from unittest.mock import Mock
from types import SimpleNamespace
import pytest
from src.indexing import chunks, embed, validate, publish


def test_pages():
    pages = [dict(page_number=i, text="ação "*900, tables=[dict(rows=[["A","B"],["2","3"]],bbox=[])])
             for i in (1, 2)]
    rows = list(chunks(pages))
    assert len({(r["page_number"],r["chunk_index"]) for r in rows}) == len(rows)
    assert rows[-1]["content"] == "A | B\n2 | 3"
    assert rows[-1]["content_type"] == "table"
    assert len(rows) > 4


def test_batches(tmp_path):
    ai = Mock()
    def request(**args):
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.,2.]) for _ in args["contents"]])
    ai.models.embed_content.side_effect = request
    rows = [{"content":str(i)} for i in range(17)] + [{"content":"0"}]
    for _ in range(2):
        embed(ai,rows,tmp_path,"test",2)
    assert ai.models.embed_content.call_count == 2
    assert all(row["embedding"] == [1.,2.] for row in rows)


@pytest.mark.parametrize("values", [[0,0],[float("nan"),1],[1]])
def test_bad_vector(values):
    with pytest.raises(ValueError):
        validate(values,2)


def test_failed_upload():
    db = Mock()
    table = db.table.return_value
    table.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
        "id":"doc","status":"pending"}
    table.upsert.return_value.execute.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        publish(db,"hash",[{"content":"teste"}])
    db.rpc.assert_not_called()


def test_sdk_batch(monkeypatch, tmp_path):
    import httpx
    import json
    from google import genai

    def send(self, request, **kwargs):
        payload = json.loads(request.content)
        assert len(payload["requests"]) == 2
        return httpx.Response(200, request=request, json={"embeddings":[{"values":[1,2]},{"values":[2,1]}]})
    monkeypatch.setattr(httpx.Client, "send", send)
    rows = [{"content":"frete"},{"content":"custo"}]
    with genai.Client(api_key="fake", vertexai=False) as ai:
        embed(ai,rows,tmp_path,"gemini-embedding-001",2)
    assert rows[1]["embedding"] == [2,1]


def test_rate_limit(monkeypatch, tmp_path):
    from src import indexing
    sleep = Mock()
    monkeypatch.setattr(indexing.time, "sleep", sleep)
    ai = Mock()
    err = indexing.errors.ClientError(429, {"error": {"code": 429}})
    response = SimpleNamespace(embeddings=[SimpleNamespace(values=[1., 2.])])
    ai.models.embed_content.side_effect = [err, response]
    embed(ai, [{"content": "teste"}], tmp_path, "test", 2)
    sleep.assert_called_once_with(65)
    assert ai.models.embed_content.call_count == 2
