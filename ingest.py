import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from supabase import create_client

from src.buckets import provision
from src.ingestion import REPORTS, download, prepare, stage


def main():
    parser = argparse.ArgumentParser(description="Preparar o acervo da ANTT")
    parser.add_argument("--reports", type=int, nargs="+", choices=REPORTS, default=list(REPORTS))
    parser.add_argument("--upload", action="store_true", help="Enviar ao Supabase")
    parser.add_argument("--local", type=Path, help="Pasta com 1.pdf a 8.pdf")
    args = parser.parse_args()
    db = None
    if args.upload:
        load_dotenv(".env")
        try:
            db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"])
            provision(db.storage)
        except Exception:
            raise SystemExit("Confira credenciais administrativas e buckets privados.") from None
    failed = False
    for number in args.reports:
        try:
            data = (args.local / f"{number}.pdf").read_bytes() if args.local else download(number)
            record, pages = prepare(number, data)
            status = stage(db, record, data) if db is not None else "local"
            print(number, status, len(pages), "páginas", record["file_hash"])
        except Exception as error:
            print(number, "falha", type(error).__name__)
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
