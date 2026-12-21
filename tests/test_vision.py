import json
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from src.vision import analyze, candidate, process, pymupdf


def test_small_logo():
    row = dict(images=[[0, 0, 30, 30]], vector_regions=[], tables=[], requires_ocr=False)
    assert not candidate(row)
    assert candidate(dict(row, vector_regions=[[0, 0, 120, 80]]))


def test_cache_and_model(tmp_path):
    client = Mock()
    generate = client.models.generate_content
    generate.return_value.text = '{"items":[]}'
    for model in ("a", "a", "b"):
        analyze(client, model, b"test", tmp_path)
    assert generate.call_count == 2


def test_invalid_not_cached(tmp_path):
    client = Mock()
    client.models.generate_content.return_value.text = '{"items":[{"kind":"other"}]}'
    with pytest.raises(ValidationError):
        analyze(client, "model", b"test", tmp_path)
    assert not list(tmp_path.glob("*.json"))


def test_page_reference(tmp_path):
    folder = tmp_path / "digest"
    folder.mkdir()
    with pymupdf.open() as doc:
        doc.new_page()
        doc.new_page().insert_text((20, 40), "Diesel")
        doc.save(folder / "original.pdf")
    rows = [dict(page_number=i, requires_ocr=i == 2, tables=[], images=[], vector_regions=[])
            for i in (1, 2)]
    (folder / "pages-v1.json").write_text(json.dumps(rows))
    client = Mock()
    client.models.generate_content.return_value.text = json.dumps(dict(items=[
        dict(kind="ocr", description="Diesel", values=[], limitations=["sem preço"])]))
    assert process(folder, client, "flash") == 1
    out = folder / "vision"
    assert (out / "page-2.png").read_bytes().startswith(b"\x89PNG")
    result = json.loads((out / "page-2.json").read_text(encoding="utf8"))
    assert result["file_hash"] == folder.name and result["page_number"] == 2
    assert result["items"][0]["limitations"] == ["sem preço"]


def test_sdk_payload(tmp_path, monkeypatch):
    import httpx
    from google import genai

    def send(self, request, **kwargs):
        payload = json.loads(request.content)
        assert payload["generationConfig"]["responseMimeType"] == "application/json"
        image = payload["contents"][0]["parts"][1]["inlineData"]
        assert image.get("mimeType", image.get("mime_type")) == "image/png"
        part = {"text": '{"items":[]}'}
        return httpx.Response(200, request=request, json={
            "candidates": [{"content": {"role": "model", "parts": [part]}}]})

    monkeypatch.setattr(httpx.Client, "send", send)
    with genai.Client(api_key="fake", vertexai=False) as client:
        assert analyze(client, "flash", b"test", tmp_path).items == []


def test_disabled(monkeypatch):
    from src import vision
    monkeypatch.setattr("sys.argv", ["vision", "data", "--gemini"])
    monkeypatch.setattr(vision, "load_dotenv", Mock())
    monkeypatch.delenv("ENABLE_VISION", raising=False)
    with pytest.raises(SystemExit) as exc:
        vision.main()
    assert exc.value.code == 2
