from unittest.mock import Mock

import pymupdf
import pytest

from src import ingestion as ing


@pytest.fixture
def sample():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 50), "Transporte e custos operacionais de combustivel")
        for i in (100, 160, 220):
            page.draw_line((100, i), (220, i))
            page.draw_line((i, 100), (i, 220))
        for x in (110, 170):
            for y in (130, 190):
                page.insert_text((x, y), "42")
        doc.new_page()
        return doc.tobytes()


def test_extraction_cache(tmp_path, sample, monkeypatch):
    record, pages = ing.prepare(1, sample, tmp_path)
    assert record["total_pages"] == 2
    assert pages[0]["tables"][0]["rows"] == [["42"] * 2] * 2
    assert pages[0]["vector_regions"]
    assert pages[1]["requires_ocr"] and pages[1]["page_number"] == 2
    monkeypatch.setattr(ing, "extract_page", Mock(side_effect=AssertionError))
    assert ing.prepare(1, sample, tmp_path) == (record, pages)


def test_stage(tmp_path, sample):
    record, _ = ing.prepare(1, sample, tmp_path)
    db = Mock()
    table = db.table.return_value
    lookup = table.select.return_value.eq.return_value.execute.return_value
    bucket = db.storage.from_.return_value
    bucket.exists.return_value = False
    lookup.data = []
    assert ing.stage(db, record, sample) == "pending"
    lookup.data = [{"id": "existing"}]
    assert ing.stage(db, record, sample) == "já cadastrado"
    bucket.upload.assert_called_once()
    table.insert.assert_called_once_with(record)


def test_failure(tmp_path, sample):
    record, _ = ing.prepare(1, sample, tmp_path)
    db = Mock()
    db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
    bucket = db.storage.from_.return_value
    bucket.exists.return_value = False
    bucket.upload.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        ing.stage(db, record, sample)
    db.table.return_value.insert.assert_not_called()


def test_invalid(tmp_path):
    with pytest.raises(pymupdf.FileDataError):
        ing.prepare(1, b"invalid", tmp_path)
    assert not list(tmp_path.glob("*/pages*.json"))
