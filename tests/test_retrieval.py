from unittest.mock import Mock
from uuid import uuid4

import pytest

from src.retrieval import retrieve


def test_lexical():
    db = Mock()
    doc = uuid4()
    retrieve(db, " diesel ", [doc, doc])
    db.rpc.assert_called_once_with("search_context", dict(question="diesel",
        selected=[str(doc)], model_name=None, query_embedding=None))


@pytest.mark.parametrize("question,docs", [(" ",[uuid4()]), ("frete",[])])
def test_empty(question, docs):
    db, ai = Mock(), Mock()
    assert retrieve(db, question, docs, ai=ai) == []
    ai.models.embed_content.assert_not_called()
    db.rpc.assert_not_called()


def test_semantic():
    db, ai = Mock(), Mock()
    ai.models.embed_content.return_value.embeddings = [Mock(values=[1, 0])]
    retrieve(db, "frete", [uuid4()], ai=ai, model="m", dim=2)
    assert ai.models.embed_content.call_args.kwargs["config"].task_type == "RETRIEVAL_QUERY"
    assert db.rpc.call_args.args[1]["query_embedding"] == [1, 0]
    with pytest.raises(ValueError):
        retrieve(db, "frete", [uuid4()], ai=ai, model="m", dim=3)
    assert db.rpc.call_count == 1
