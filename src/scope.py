"""Seleção por sinais textuais, sem regras específicas de um relatório."""
import re

from .retrieval import report_numbers

PROPOSAL = re.compile(
    r"\b(?:metodologia|modelo|método|estrutura|abordagem)\b.{0,50}?\b(?:propost[ao]|sugerid[ao])\b"
    r"|\bproposta (?:do|de|da|para)\b", re.I)
BASELINE = re.compile(
    r"\b(?:original|analisad[ao]|anterior|resolução|vigente)\b", re.I)
COMPARE = re.compile(r"\b(?:compar\w+|diferenç\w*|diferem|contraste|versus|ambas)\b", re.I)
LIST = re.compile(r"\b(?:componentes|elementos|parcelas|itens|tópicos|liste|enumere)\b", re.I)
EXPLAIN = re.compile(r"\b(?:expli\w+|significado|detalh\w+|defina|função)\b", re.I)
ENUM = re.compile(r"^\s*(?:[ivxl]+|\d{1,2}|[a-z])\)", re.M | re.I)
NORM = re.compile(r"\b(?:resolução|lei|decreto)\s*(?:ANTT\s*)?(?:n[º°.]?\s*)?([\d.]+)", re.I)


def intent(question):
    text = " ".join(question.split())
    proposed = PROPOSAL.search(text)
    original = BASELINE.search(text)
    if COMPARE.search(text) or (proposed and original and re.search(r"\be (?:a |da |na )?(?:proposta|original|metodologia|resolução)", text, re.I)):
        return "comparação"
    if re.search(r"\bvigente\b", text, re.I):
        return "vigência"
    if proposed:
        return "proposta"
    if original and re.search(r"metodologia|modelo|método|estrutura|resolução", text, re.I):
        return "analisada"
    return ""


def select_scope(question, hits):
    """Usar a página como contexto, sem modificar texto, posição ou citações."""
    scope = intent(question)
    requested = report_numbers(question)
    if requested:
        hits = [h for h in hits if requested.intersection(report_numbers(h["document_title"]))]
    if len(requested) > 1 or scope not in ("proposta", "analisada", "comparação"):
        return hits
    pages = {}
    for h in hits:
        pages.setdefault((h["document_id"], h["page_number"]), []).append(h)
    proposed, original, other = [], [], []
    norms = set(NORM.findall(question))
    for group in pages.values():
        text = " ".join(" ".join(h["content"].split()) for h in group)
        if PROPOSAL.search(text):
            proposed.extend(group)
        elif (set(NORM.findall(text)) & norms if norms else BASELINE.search(text)):
            original.extend(group)
        else:
            other.extend(group)
    if not (proposed or original or other):
        return []
    # Respeitar o ranking e a diversidade de documentos quando a comparação
    # não menciona alternativas metodológicas.
    if scope == "comparação" and not re.search(r"propost|original|analisad|resolução", question, re.I):
        return hits
    if scope == "comparação":
        if proposed and original:
            return proposed[:2] + original[:2] + proposed[2:] + original[2:] + other
        return hits
    if scope == "analisada":
        return original + other
    if not proposed:
        return other
    if LIST.search(question) and EXPLAIN.search(question):
        # Preservar definições de apoio sem importar outra enumeração sem escopo.
        other = [h for h in other if len(ENUM.findall(h["content"])) < 2
                 and not re.search(r"(?im)^\s*tabela\s+\d+", h["content"])]
    if LIST.search(question) and not EXPLAIN.search(question):
        # Uma enumeração explícita evita incorporar uma segunda lista sem escopo identificado.
        if any(len(ENUM.findall(h["content"])) >= 2 for h in proposed):
            return proposed
    return proposed + other


def repeated_detail(label, text):
    """Detectar repetição literal mesmo com notação entre parênteses."""
    def terms(value):
        clean = re.sub(r"\([^()]{1,24}\)", "", value.lower())
        return set(re.findall(r"\w+", clean)) - {"custo", "custos", "da", "de", "do", "das", "dos", "e"}
    return bool(terms(label)) and terms(text) <= terms(label)
