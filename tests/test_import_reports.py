from unittest.mock import Mock

import pytest

from src import import_reports as job


def test_resume(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(job.time, "sleep", sleep)
    db, ai = Mock(), Mock()
    doc = {"id":"demo","status":"pending"}
    table = db.table.return_value
    table.select.return_value.eq.return_value.single.return_value.execute.return_value.data = doc
    query = table.select.return_value.eq.return_value.order.return_value.order.return_value
    saved = []
    query.range.side_effect = lambda a,b: Mock(execute=lambda: Mock(data=saved[a:b+1]))
    table.insert.side_effect = lambda rows: Mock(execute=lambda: saved.extend(rows))
    sizes = []

    def fake(ai, batch, cache, model, dim):
        sizes.append(len(batch))
        if len(sizes) == 2:
            raise TimeoutError
        for row in batch:
            row.update(embedding_model=model,embedding_dim=dim)

    monkeypatch.setattr(job, "embed", fake)
    pages = [dict(page_number=i+1,text=str(i),tables=[]) for i in range(39)]
    args = (db, ai, "model", dict(file_hash="hash",total_pages=39), pages, job.Budget(Mock()))
    args[-1].db.rpc.return_value.execute.return_value.data = 16
    with pytest.raises(TimeoutError):
        job.index(*args)
    assert len(saved) == 16
    db.rpc.assert_not_called()
    job.index(*args)
    assert sizes == [16,16,16,7] and len(saved) == 39
    db.rpc.assert_called_once_with("publish_text", {"target":"demo","expected":39})
    doc["status"] = "ready"
    job.index(*args)
    assert len(sizes) == 4
    assert sleep.call_count == 3
    sleep.assert_called_with(20)


def test_incompatible():
    with pytest.raises(ValueError):
        job.remaining([dict(page_number=1,chunk_index=0)],
                      [dict(page_number=1,chunk_index=0,embedding_model="old")],"new")


def test_missing(monkeypatch):
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    with pytest.raises(SystemExit, match="SUPABASE_SECRET_KEY"):
        job.main()


def test_budget():
    db = Mock()
    budget = job.Budget(db)
    result = db.rpc.return_value.execute.return_value
    result.data = 4
    assert budget.take(16) == 4
    result.data = 0
    with pytest.raises(job.DailyLimit):
        budget.take(12)


def test_finished_schedule(monkeypatch):
    for k in ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "GEMINI_API_KEY",
              "GEMINI_EMBEDDING_MODEL", "REPORT", "TRIGGER"):
        monkeypatch.setenv(k, {"SUPABASE_URL":"https://demo.supabase.co",
                               "SUPABASE_SECRET_KEY":"sb_secret_demo","REPORT":"todos",
                               "TRIGGER":"schedule"}.get(k,"demo"))
    db = Mock()
    db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {"source_url": url} for url in job.REPORTS.values()]
    monkeypatch.setattr(job, "create_client", lambda *_: db)
    monkeypatch.setattr(job, "download", Mock(side_effect=AssertionError))
    job.main()
    db.rpc.assert_not_called()
