from unittest.mock import Mock
from diagnostics.evaluate import cases, coverage, evaluate, numeric_flags, summary
from src.retrieval import report_numbers


def test_corpus():
    dev, hold = list(cases("dev")), list(cases("holdout"))
    assert (len(dev), len(hold)) == (60, 20)
    assert len({r["question"] for r in dev+hold}) == 80
    for rows in (dev, hold):
        assert {int(p.split(":")[0]) for r in rows for p in r["refs"]} == set(range(1, 9))
        for i, row in enumerate(rows):
            assert row["rubric"]
            if row["kind"] == "memoria":
                assert i and rows[i-1]["group"] == row["group"]
            else:
                assert report_numbers(row["question"]) == {int(p.split(":")[0]) for p in row["refs"]}


def test_all_sources_required():
    row = dict(kind="comparacao", refs=["1:53", "2:13"])
    assert not coverage(row, ["1:53", "1:53", "1:13"])
    assert coverage(row, ["2:13", "1:53"])
    assert coverage(dict(row, kind="ausente"), []) is None
    assert coverage(row, None) is None


def test_numeric():
    assert numeric_flags("12.551 e R$ 114,52 [1]", ["12551", "114.52", "1"]) == ["1"]


def test_latency_excludes_skips():
    stats = summary([dict(status="search", ms=30, retrieved=False),
                     dict(status="error", ms=70), dict(status="skipped")])
    assert stats["retrieved"] == [0, 1]
    assert stats["p50_ms"] == 30 and stats["p95_ms"] == 70 and stats["errors"] == 1


def test_lexical_scope(monkeypatch):
    search = Mock(return_value=[dict(document_id="one", page_number=57)])
    monkeypatch.setattr("src.generation.retrieve", search)
    titles = {"one": "RT 1", "two": "RT 2"}
    r = evaluate(next(cases("dev")), "lexical", None, None, titles, [])
    assert r["retrieved"] and search.call_args.args[2] == ["one"]
    assert search.call_args.kwargs["ai"] is None


def test_full_separates_hit_from_citation(monkeypatch):
    from src import generation
    import json
    monkeypatch.setenv("GEMINI_GENERATION_MODEL", "mock")
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    def hit(p):
        return dict(document_id="one", document_title="RT 1", page_number=p, chunk_id=str(p),
                    source_url="https://www.gov.br/antt/a.pdf", content=f"Evidência da página {p}.")
    monkeypatch.setattr(generation, "retrieve", lambda *a, **k: [hit(57), hit(22)])
    draft = json.dumps(dict(blocks=[dict(text="Outra evidência", evidence=[
        dict(source=2, quote="Evidência da página 22.")])]))
    monkeypatch.setattr(generation.groq_api, "complete", lambda *a: (draft, 20))
    history = []
    result = evaluate(next(cases("dev")), "full", None, None, {"one": "RT 1"}, history)
    assert result["retrieved"] and not result["cited"]
    assert result["validation"][0]["pages"] == ["1:57", "1:22"]
    assert len(history) == 1


def test_preflight_stops_before_embeddings(monkeypatch):
    import pytest
    from diagnostics.evaluate import APIError, check_search
    search = Mock(side_effect=APIError(dict(code="42501", message="private", details="", hint="")))
    monkeypatch.setattr("src.generation.retrieve", search)
    with pytest.raises(SystemExit, match="42501") as err:
        check_search(Mock(), {"id": "RT 1"})
    assert "private" not in str(err.value)
    assert search.call_args.kwargs.get("ai") is None
