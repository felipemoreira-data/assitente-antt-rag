"""Ingestão dos relatórios oficiais, independente do Streamlit."""
import hashlib
import json
from pathlib import Path

import httpx
import pymupdf as pdf

BASE = (
    "https://www.gov.br/antt/pt-br/assuntos/cargas/arquivos/"
    "arquivos-politica-nacional-de-pisos-minimos-de-frete/"
    "arquivos-etapas-de-implementacao-da-pnpm-trc/"
)
REPORTS = {i: BASE + f"relatorio-tecnico-{i}-fealq-esalq-log-usp.pdf"
           for i in range(1, 9)}


def download(number):
    with httpx.stream("GET", REPORTS[number], timeout=90,
                      headers={"Accept": "application/pdf"}) as response:
        response.raise_for_status()
        data = bytearray()
        for block in response.iter_bytes(65536):
            data.extend(block)
            if len(data) > 128 * 1024**2:
                raise ValueError("PDF excede 128 MiB")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Resposta sem cabeçalho PDF")
    return bytes(data)


def extract_page(page):
    text = page.get_text("text", sort=True).strip()
    images = [list(item["bbox"]) for item in page.get_image_info()
              if min(item["width"], item["height"]) >= 48]
    paths = page.get_drawings()
    regions = [list(rect) for rect in page.cluster_drawings(drawings=paths)
               if rect.width >= 70 and rect.height >= 45] if paths else []
    tables = [{"bbox": list(t.bbox), "rows": t.extract()}
              for t in page.find_tables(strategy="lines_strict", paths=paths).tables
              if t.row_count >= 2 and t.col_count >= 2] if paths else []
    return dict(page_number=page.number + 1, text=text, tables=tables,
                images=images, vector_regions=regions, requires_ocr=len(text) < 35)


def prepare(number, data, root=Path("data")):
    digest = hashlib.sha256(data).hexdigest()
    folder = root / digest
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / "pages-v1.json"
    if not output.exists():
        with pdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or not len(doc):
                raise ValueError("PDF vazio ou protegido")
            pages = [extract_page(page) for page in doc]
        temp = output.with_suffix(".tmp")
        temp.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf8")
        temp.replace(output)
    else:
        pages = json.loads(output.read_text(encoding="utf8"))
    original = folder / "original.pdf"
    if not original.exists() or hashlib.sha256(original.read_bytes()).hexdigest() != digest:
        original.write_bytes(data)
    record = dict(title=f"Relatório Técnico {number} — FEALQ/ESALQ-LOG/USP",
                  source_url=REPORTS[number], file_hash=digest,
                  storage_path=f"{digest}/original.pdf", total_pages=len(pages))
    (folder / f"report-{number}.json").write_text(json.dumps(record), encoding="utf8")
    return record, pages


def stage(db, record, data):
    """O documento permanece pending até a indexação completa."""
    if hashlib.sha256(data).hexdigest() != record["file_hash"]:
        raise ValueError("Hash divergente")
    table = db.table("documents")
    found = table.select("id").eq("file_hash", record["file_hash"]).execute().data
    if found:
        return "já cadastrado"
    bucket = db.storage.from_("antt-documents")
    path = record["storage_path"]
    if not bucket.exists(path):
        bucket.upload(path, data, {"content-type": "application/pdf"})
    elif bucket.download(path) != data:
        raise ValueError("Arquivo remoto divergente")
    table.insert(record).execute()
    return "pending"
