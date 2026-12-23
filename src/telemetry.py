"""Diagnóstico por consulta, isolado do logger raiz do Streamlit."""
from contextvars import ContextVar
import logging
from uuid import uuid4

_request = ContextVar("request_id", default=None)
_console = logging.getLogger("antt.consulta")
_console.setLevel(logging.INFO)
_console.propagate = False
if not _console.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("consulta=%(request_id)s %(message)s"))
    _console.addHandler(handler)


def logger():
    request_id = _request.get()
    if request_id is None:
        return logging.getLogger("src.generation")
    return logging.LoggerAdapter(_console, {"request_id": request_id})


def begin():
    return _request.set(uuid4().hex[:16])


def end(token):
    _request.reset(token)


def gemini_name(model):
    name = model.removeprefix("models/")
    return name if name in ("gemini-helium", "gemini-4-hydrogen") else "personalizado"
