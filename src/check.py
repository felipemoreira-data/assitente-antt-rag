import logging
import os

import httpx
from dotenv import load_dotenv

from .config import Settings


def supabase_check(settings):
    settings.database()
    response = httpx.get(settings.url + "/auth/v1/settings", timeout=10,
                         headers={"apikey": settings.public_key})
    response.raise_for_status()
    return isinstance(response.json(), dict)


def gemini_check(settings):
    with settings.ai() as client:
        models = client.models.list()
        names = sorted(m.name for m in models if m.name and
                       ("flash" in m.name or "embedding" in m.name))
        print("Modelos disponíveis", ", ".join(names))
        return all(any(term in name for name in names)
                   for term in ("flash", "embedding"))


def run(env):
    try:
        settings = Settings.read(env)
    except ValueError as error:
        print(error)
        return 2
    failed = False
    for name, check in [("Supabase Auth", supabase_check), ("Gemini", gemini_check)]:
        try:
            ok = check(settings)
        except Exception:
            # Erros dos SDKs podem incluir dados da requisição.
            ok = False
        print(name, "OK" if ok else "Falha. Confira rede, chave e disponibilidade.")
        failed |= not ok
    return int(failed)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    load_dotenv(".env")
    raise SystemExit(run(os.environ))
