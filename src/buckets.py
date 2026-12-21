"""Provisionamento exclusivo do administrador de ingestão."""
import os

from dotenv import load_dotenv
from supabase import create_client


def provision(storage):
    buckets = {b.id: b for b in storage.list_buckets()}
    names = ("antt-documents", "antt-images")
    for name in names:
        if name in buckets and buckets[name].public is not False:
            raise ValueError(f"Revise a privacidade de {name}")
    for name in names:
        if name not in buckets:
            storage.create_bucket(name, options={"public": False})


if __name__ == "__main__":
    load_dotenv(".env")
    try:
        db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"])
        provision(db.storage)
    except Exception:
        raise SystemExit("Falha ao preparar buckets. Confira acesso e privacidade.") from None
    print("Buckets privados preparados.")
