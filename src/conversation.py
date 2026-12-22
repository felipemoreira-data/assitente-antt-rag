"""Contexto efêmero e apresentação dos blocos com evidências verificadas."""
import re
from urllib.parse import quote, urlsplit

POSITIONS = ("primeir", "segund", "terceir", "quart", "quint", "sext", "sétim",
             "oitav", "non", "décim", "últim", "penúltim")
POSITION = re.compile(
    rf"\b(?:({'|'.join(POSITIONS)})[oa] (?:componente|item|linha|parcela|ponto)"
    r"|(?:componente|item|linha|parcela) (\d{1,3})(?![.,]\d))\b", re.I)


def referenced_label(question, history):
    matches = list(POSITION.finditer(question))
    if len(matches) != 1 or not history:
        return ""
    labels = getattr(history[-1][1], "item_labels", ())
    if not isinstance(labels, list) or not labels:
        return ""
    stem, number = matches[0].groups()
    if number:
        index = int(number) - 1
    else:
        stem = stem.casefold()
        index = {"últim": len(labels)-1, "penúltim": len(labels)-2}.get(stem, POSITIONS.index(stem))
    return labels[index][:240] if 0 <= index < len(labels) else ""


FOLLOW_UP = re.compile(
    r"^(?:como (?:é|são|se) calculad[oa]s?|quais são|qual a diferença|pode detalhar|por que)\s*[?.!]*$|"
    r"^(?:em tabela|em resumo|pode explicar melhor|como assim|quais deles|dê exemplos|aprofunde|"
    r"e|mas|então|também|compare|resuma|explique melhor|detalhe|continue|"
    r"reescreva|transforme|organize|mostre em|faça uma tabela|por quê|como assim)\b"
    r"|\b(?:isso|isto|esses?|essas?|ness[ea]s?|dess[ea]s?|deles?|delas?|"
    r"anterior|acima|(?:primeir|segund|terceir|quart|últim)[oa] (?:item|ponto|linha|parcela)|item \d+|ele|ela|eles|elas)\b", re.I)


def contextualize(question, history):
    recent = []
    for prompt, answer in history[-3:]:
        if answer.status == "ok":
            recent.append(dict(question=prompt[:400],
                               answer=re.sub(r"\[\d+\]", "", answer.text)[:800]))
    query = question.strip()
    if not (FOLLOW_UP.search(query) or POSITION.search(query)):
        return query[:2000], []
    if recent:
        query += " " + " ".join(turn["question"] for turn in reversed(recent))
        query += " " + recent[-1]["answer"][:240]
    return query[:2000], recent


def escape(text):
    # A aplicação controla a sintaxe Markdown e os separadores de tabela.
    return re.sub(r"([\\\x60*_{}<>|~$#!\[\]])", r"\\\1", text)


def pdf_page(source):
    url = urlsplit(source["url"])
    page = source["page"]
    if url.scheme == "https" and url.netloc == "www.gov.br" and type(page) is int and page > 0:
        return quote(url._replace(fragment=f"page={page}").geturl(), safe=":/%?&=#+,;@")


def render(rows):
    sections = []
    previous = None
    for kind, label, text, refs in rows:
        label, text = escape(label), escape(text)
        if kind == "row":
            if previous != kind:
                sections.append("| Item | Detalhes | Fontes |\n| --- | --- | --- |")
            sections[-1] += f"\n| {label} | {text} | {refs} |"
        else:
            line = (f"**{label}** — " if label else "") + f"{text} {refs}"
            if kind == "paragraph" and label:
                sections.append(f"#### {label}\n\n{text} {refs}")
            elif kind == "bullet" and previous == kind:
                sections[-1] += "\n- " + line
            else:
                sections.append(("- " if kind == "bullet" else "") + line)
        previous = kind
    return "\n\n".join(sections)


def local_reply(question, titles, selected):
    command = " ".join(question.casefold().split()).rstrip("!.?")
    if command in {"oi", "olá", "ola", "bom dia", "boa tarde", "boa noite",
                   "ajuda", "o que você consegue fazer", "como usar"}:
        return ("Posso consultar os relatórios selecionados, comparar metodologias e "
                "mostrar as páginas citadas. Experimente perguntar quais custos entram no piso mínimo.")
    if command in {"quais relatórios estão disponíveis", "listar relatórios", "acervo"}:
        return "Relatórios disponíveis\n" + "\n".join(f"• {title}" for title in titles.values())
    if command == "quais relatórios estão selecionados":
        return "Relatórios selecionados\n" + "\n".join(f"• {titles[i]}" for i in selected)
    return None


def cached_answer(question, history):
    # O histórico já é limitado à sessão, à seleção atual e às últimas 20 trocas.
    query = question.strip()
    if FOLLOW_UP.search(query) or POSITION.search(query):
        return None
    for prompt, answer in reversed(history):
        if prompt.strip() == query:
            return answer if answer.status == "ok" and answer.sources else None
    return None
