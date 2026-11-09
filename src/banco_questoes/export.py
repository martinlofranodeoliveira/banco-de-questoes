"""Exportações determinísticas de bancos já validados.

O XML segue o formato público do Moodle 4.5. ElementTree cuida da camada
XML; ``html.escape`` cuida, separadamente, do texto destinado ao HTML.
Nenhum conteúdo fornecido no banco é interpretado como marcação.
"""

from __future__ import annotations

import base64
from collections import Counter
from dataclasses import asdict
from decimal import Decimal, localcontext
from html import escape
import xml.etree.ElementTree as ET

from .models import (
    Bank,
    FRACTION_DECIMAL_PLACES,
    FRACTION_SOURCE_URL,
    MOODLE_FRACTIONS,
    MOODLE_REVISION,
    POSITIVE_SUM_TOLERANCE,
    Question,
    bank_diagnostics,
)

__all__ = ["moodle_xml", "review_html", "report_dict", "report_markdown"]

_TYPE_LABELS = {
    "single_choice": "Escolha única",
    "multiple_choice": "Escolha múltipla",
    "truefalse": "Verdadeiro ou falso",
    "shortanswer": "Resposta curta",
    "numerical": "Resposta numérica",
}
_CHOICE_TYPES = {"single_choice", "multiple_choice", "truefalse"}


def _text_html(text: str) -> str:
    """Converte texto simples em parágrafos, sem aceitar HTML de entrada."""
    if not text:
        return ""
    text = escape(text.replace("\r\n", "\n").replace("\r", "\n"), quote=True)
    paragraphs = [part.replace("\n", "<br>\n") for part in text.split("\n\n")]
    return "<p>" + "</p>\n<p>".join(paragraphs) + "</p>"


def _node(parent: ET.Element, name: str, text: str) -> ET.Element:
    child = ET.SubElement(parent, name)
    child.text = text
    return child


def _html_node(parent: ET.Element, name: str, text: str) -> ET.Element:
    child = ET.SubElement(parent, name, {"format": "html"})
    _node(child, "text", _text_html(text))
    return child


def moodle_xml(bank: Bank) -> bytes:
    """Compila os cinco tipos suportados em Moodle XML UTF-8, com gabaritos.

    Respostas curtas preservam os padrões e escapes do Moodle como texto
    simples; alternativas de múltipla escolha são fragmentos HTML escapados.
    Referência: https://docs.moodle.org/405/en/Moodle_XML_format
    """
    root = ET.Element("quiz")
    previous_category: tuple[str, ...] | None = None
    for question in bank.questions:
        if question.category != previous_category:
            category = ET.SubElement(root, "question", {"type": "category"})
            _node(ET.SubElement(category, "category"), "text", "$course$/" + "/".join(question.category))
            previous_category = question.category

        question_type = (
            "multichoice"
            if question.type in {"single_choice", "multiple_choice"}
            else question.type
        )
        item = ET.SubElement(root, "question", {"type": question_type})
        _node(ET.SubElement(item, "name"), "text", question.name)
        _node(item, "idnumber", question.id)
        questiontext = _html_node(item, "questiontext", question.text)
        if question.image:
            asset = question.image
            questiontext.find("text").text += (
                '<p><img src="@@PLUGINFILE@@/' + escape(asset.filename, quote=True)
                + '" alt="' + escape(asset.alt, quote=True)
                + f'" width="{asset.width}" height="{asset.height}"></p>'
            )
            file = ET.SubElement(
                questiontext,
                "file",
                {"name": asset.filename, "path": "/", "encoding": "base64"},
            )
            file.text = base64.b64encode(asset.data).decode("ascii")
        _html_node(item, "generalfeedback", question.feedback)
        _node(item, "defaultgrade", question.points)
        _node(item, "penalty", question.penalty)
        _node(item, "hidden", "0")
        tags = ET.SubElement(item, "tags")
        for tag in question.tags:
            _node(ET.SubElement(tags, "tag"), "text", tag)

        if question.type in {"single_choice", "multiple_choice"}:
            _node(item, "single", "true" if question.type == "single_choice" else "false")
            _node(item, "shuffleanswers", "1" if question.shuffle else "0")
            _node(item, "answernumbering", "abc")
            for feedback in ("correctfeedback", "partiallycorrectfeedback", "incorrectfeedback"):
                _html_node(item, feedback, "")
        elif question.type == "shortanswer":
            _node(item, "usecase", "1" if question.case_sensitive else "0")
        elif question.type == "numerical":
            # Moodle's UNITNONE is 3; no unit definitions are emitted.
            _node(item, "unitgradingtype", "0")
            _node(item, "unitpenalty", "0")
            _node(item, "showunits", "3")
            _node(item, "unitsleft", "0")

        for answer in question.answers:
            formatted = question.type in {"single_choice", "multiple_choice"}
            attributes = {"fraction": answer.fraction, "format": "html" if formatted else "plain_text"}
            output = ET.SubElement(item, "answer", attributes)
            value = answer.value if question.type == "numerical" else answer.text
            _node(output, "text", _text_html(value) if formatted else value)
            _html_node(output, "feedback", answer.feedback)
            if question.type == "numerical":
                _node(output, "tolerance", answer.tolerance)

    ET.indent(root, space="  ")
    serialized = ET.tostring(root, encoding="utf-8", xml_declaration=True, short_empty_elements=False)
    # XML normaliza CR literais (inclusive CRLF) antes de entregar o texto ao
    # consumidor. Referências de caractere preservam os padrões de resposta e
    # demais campos diretos; entidades literais da entrada já estão escapadas.
    return serialized.replace(b"\r", b"&#13;") + b"\n"


_STYLE = """
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #172534; background: #fff; }
body { max-width: 54rem; margin: 2.5rem auto; padding: 0 1.5rem; line-height: 1.6; }
h1 { line-height: 1.2; font-size: 2rem; overflow-wrap: anywhere; }
h2 { line-height: 1.3; font-size: 1.25rem; overflow-wrap: anywhere; }
h3 { font-size: 1rem; margin-bottom: .4rem; }
p { white-space: pre-wrap; overflow-wrap: anywhere; }
.notice { border: 2px solid #263e51; padding: .8rem 1rem; }
.question { border-top: 1px solid #a8b2ba; margin-top: 2rem; padding-top: 1rem; }
.metadata { display: grid; grid-template-columns: fit-content(40%) minmax(0, 1fr); gap: .1rem .8rem; font-size: .9rem; color: #35485a; }
.metadata dt { font-weight: 650; overflow-wrap: anywhere; }
.metadata dd { margin: 0; overflow-wrap: anywhere; }
.answers { padding-left: 1.6rem; }
.answers li { padding-left: .35rem; margin-bottom: .8rem; }
.answers li > p:first-child { margin-top: 0; }
.score { font-weight: 650; }
.feedback { border-left: 3px solid #a8b2ba; padding-left: .8rem; }
.feedback > p:first-child { margin-top: 0; }
.pattern { white-space: pre-wrap; overflow-wrap: anywhere; font-family: ui-monospace, monospace; }
.response-space { min-height: 4rem; border-bottom: 1px solid #a8b2ba; margin: 1rem 0; }
figure { margin: 1rem 0; }
img { max-width: 100%; height: auto; }
footer { margin-top: 3rem; font-size: .85rem; color: #35485a; }
@media print {
  @page { margin: 18mm; }
  body { max-width: none; margin: 0; padding: 0; font-size: 10.5pt; }
  h1, h2, h3 { break-after: avoid; }
  figure, .answers li, .feedback { break-inside: avoid; }
  .question { padding-top: .6rem; margin-top: 1.3rem; }
  .response-space { min-height: 22mm; }
}
""".strip()


def _metadata(question: Question, *, include_answers: bool) -> str:
    fields = [
        ("Identificador", question.id),
        ("Categoria", " / ".join(question.category)),
        ("Tipo", _TYPE_LABELS[question.type]),
        ("Pontos", question.points),
    ]
    if question.tags:
        fields.append(("Tags", "; ".join(question.tags)))
    if include_answers:
        fields.append(("Penalidade no Moodle", question.penalty))
        if question.type in {"single_choice", "multiple_choice"}:
            fields.append(("Embaralhar alternativas no Moodle", "Sim" if question.shuffle else "Não"))
        if question.type == "shortanswer":
            fields.append(("Distinguir maiúsculas no Moodle", "Sim" if question.case_sensitive else "Não"))
    return '<dl class="metadata">' + "".join(
        f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>" for label, value in fields
    ) + "</dl>"


def _answers_html(question: Question, *, include_answers: bool) -> str:
    if not include_answers and question.type not in _CHOICE_TYPES:
        return '<p>Resposta:</p><div class="response-space" aria-label="Espaço para resposta"></div>'
    pieces = []
    if include_answers:
        label = "Padrões de resposta do Moodle" if question.type == "shortanswer" else "Gabarito e pesos"
        pieces.append(f"<h3>{label}</h3>")
        if question.type == "shortanswer":
            pieces.append("<p>Os padrões mantêm os curingas e escapes do Moodle.</p>")
        elif question.type == "numerical":
            pieces.append("<p>Sem unidades. A correção numérica segue o mecanismo do Moodle.</p>")
    else:
        pieces.append("<h3>Alternativas</h3>")
    pieces.append('<ol class="answers" type="a">')
    for answer in question.answers:
        pieces.append("<li>")
        if question.type == "truefalse":
            pieces.append("<p>" + ("Verdadeiro" if answer.text == "true" else "Falso") + "</p>")
        elif question.type == "numerical":
            pieces.append(f'<p>Valor: <span class="pattern">{escape(answer.value)}</span>; '
                          f'tolerância: <span class="pattern">{escape(answer.tolerance)}</span>.</p>')
        elif question.type == "shortanswer":
            pieces.append('<p class="pattern">' + escape(answer.text) + "</p>")
        else:
            pieces.append(_text_html(answer.text))
        if include_answers:
            pieces.append('<p class="score">Fração: ' + escape(answer.fraction) + "%</p>")
            if answer.feedback:
                pieces.append('<div class="feedback"><h3>Feedback da resposta</h3>'
                              + _text_html(answer.feedback) + "</div>")
        pieces.append("</li>")
    pieces.append("</ol>")
    return "\n".join(pieces)


def review_html(bank: Bank, *, include_answers: bool) -> str:
    """Cria caderno local, estático e imprimível para docente ou aluno."""
    version = "Caderno docente — contém gabarito" if include_answers else "Caderno do aluno"
    notice = (
        "Este caderno contém respostas, pesos e feedbacks. Destinado à revisão docente."
        if include_answers
        else "Enunciados e alternativas para leitura e impressão. Preencha as respostas no papel."
    )
    parts = [
        "<!doctype html>",
        '<html lang="pt-BR">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src &#x27;none&#x27;; '
        'img-src data:; style-src &#x27;unsafe-inline&#x27;; base-uri &#x27;none&#x27;; form-action &#x27;none&#x27;">',
        "<title>" + escape(bank.title) + " — " + version + "</title>",
        "<style>" + _STYLE + "</style>",
        "</head>",
        "<body>",
        "<header><h1>" + escape(bank.title) + "</h1>",
        "<p><strong>" + version + "</strong></p>",
        '<p class="notice">' + notice + "</p>",
        f"<p>{len(bank.questions)} {'questão' if len(bank.questions) == 1 else 'questões'}.</p></header>",
        "<main>",
    ]
    for index, question in enumerate(bank.questions, 1):
        parts.extend([
            '<article class="question">',
            "<h2>" + str(index) + ". " + escape(question.name) + "</h2>",
            _metadata(question, include_answers=include_answers),
            '<div class="statement">' + _text_html(question.text) + "</div>",
        ])
        if question.image:
            asset = question.image
            parts.append('<figure><img src="data:image/png;base64,'
                         + base64.b64encode(asset.data).decode("ascii")
                         + '" alt="' + escape(asset.alt, quote=True)
                         + f'" width="{asset.width}" height="{asset.height}"></figure>')
        parts.append(_answers_html(question, include_answers=include_answers))
        if include_answers and question.feedback:
            parts.append('<section class="feedback"><h3>Feedback geral</h3>'
                         + _text_html(question.feedback) + "</section>")
        parts.append("</article>")
    parts.extend([
        "</main>",
        "<footer><p>Documento de revisão. A importação e a avaliação ocorrem no Moodle.</p></footer>",
        "</body>",
        "</html>",
        "",
    ])
    return "\n".join(parts)


def report_dict(bank: Bank) -> dict:
    """Retorna contagens e avisos, sem textos de questões nem gabaritos."""
    counts = Counter(question.type for question in bank.questions)
    # Até 1000 parcelas de 1000, com sete casas, cabem com folga nesta
    # precisão. A configuração decimal do aplicativo consumidor não altera
    # o total, os relatórios nem os hashes do pacote.
    with localcontext() as context:
        context.prec = 64
        total_points = sum((Decimal(question.points) for question in bank.questions), Decimal(0))
    return {
        "schema_version": 1,
        "summary": {
            "questions": len(bank.questions),
            "categories": len({question.category for question in bank.questions}),
            "images": sum(question.image is not None for question in bank.questions),
            "total_points": format(total_points, "f"),
            "by_type": {kind: counts[kind] for kind in _TYPE_LABELS},
        },
        "grading": {
            "fraction_decimal_places": FRACTION_DECIMAL_PLACES,
            "positive_sum_tolerance": str(POSITIVE_SUM_TOLERANCE),
            "accepted_fractions": list(MOODLE_FRACTIONS),
            "moodle_revision": MOODLE_REVISION,
            "fraction_source_url": FRACTION_SOURCE_URL,
        },
        "warnings": [asdict(diagnostic) for diagnostic in bank_diagnostics(bank)],
    }


def report_markdown(bank: Bank) -> str:
    """Apresenta o relatório seguro também para uso no console."""
    report = report_dict(bank)
    summary = report["summary"]
    lines = [
        "# Relatório de validação e compilação",
        "",
        f"Questões: {summary['questions']}. Categorias: {summary['categories']}. "
        f"Imagens: {summary['images']}. Pontos totais: {summary['total_points']}.",
        "",
        "| Tipo | Quantidade |",
        "| --- | ---: |",
    ]
    lines.extend(f"| {label} | {summary['by_type'][kind]} |" for kind, label in _TYPE_LABELS.items())
    lines.extend([
        "",
        "## Regras de pontuação",
        "",
        f"As frações seguem a tabela do Moodle 4.5, com até {FRACTION_DECIMAL_PLACES} casas decimais. "
        f"A soma positiva de escolha múltipla admite diferença de até {POSITIVE_SUM_TOLERANCE} "
        "ponto percentual em relação a 100; os pesos fornecidos são mantidos.",
        "",
        "Frações aceitas (%): " + ", ".join(MOODLE_FRACTIONS) + ".",
        "",
        f"[Tabela oficial do Moodle na revisão {MOODLE_REVISION}]({FRACTION_SOURCE_URL}).",
        "",
        "## Avisos",
        "",
    ])
    if report["warnings"]:
        for diagnostic in report["warnings"]:
            lines.append("- " + escape(diagnostic["code"]) + " · " + escape(diagnostic["path"])
                         + ": " + escape(diagnostic["message"]))
    else:
        lines.append("Nenhum aviso para este banco.")
    lines.extend([
        "",
        "O XML e o caderno docente contêm gabaritos. O caderno do aluno omite respostas e feedbacks de correção.",
        "",
    ])
    return "\n".join(lines)
