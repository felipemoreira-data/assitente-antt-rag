"""Contexto efêmero e apresentação dos blocos com evidências verificadas."""
import re

FOLLOW_UP = re.compile(
    r"^(?:como (?:é|são|se) calculad[oa]s?|quais são|qual a diferença|pode detalhar|por que)\s*[?.!]*$|"
    r"^(?:e|mas|então|também|compare|resuma|explique melhor|detalhe|continue|"
    r"reescreva|transforme|organize|mostre em|faça uma tabela|por quê|como assim)\b"
    r"|\b(?:isso|isto|esses?|essas?|ness[ea]s?|dess[ea]s?|deles?|delas?|"
    r"anterior|acima|segundo item|primeiro item|ele|ela|eles|elas)\b", re.I)


def contextualize(question, history):
    recent = []
    for prompt, answer in history[-3:]:
        if answer.status == "ok":
            recent.append(dict(question=prompt[:400],
                               answer=re.sub(r"\[\d+\]", "", answer.text)[:800]))
    query = question.strip()
    if recent and FOLLOW_UP.search(query):
        query += " " + " ".join(turn["question"] for turn in reversed(recent))
        query += " " + recent[-1]["answer"][:240]
    return query[:2000], recent


def escape(text):
    # A aplicação controla a sintaxe Markdown e os separadores de tabela.
    return re.sub(r"([\\\x60*_{}<>|~$#!\[\]])", r"\\\1", text)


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
            if kind == "bullet" and previous == kind:
                sections[-1] += "\n- " + line
            else:
                sections.append(("- " if kind == "bullet" else "") + line)
        previous = kind
    return "\n\n".join(sections)
