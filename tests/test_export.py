"""Verificações semânticas das saídas, com parsers reais de XML e HTML."""

from __future__ import annotations

import base64
from dataclasses import replace
from decimal import localcontext
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from banco_questoes.export import moodle_xml, report_dict, report_markdown, review_html
from banco_questoes.bundle import bundle_bytes, json_bytes
from banco_questoes.models import Answer, Bank, ImageAsset, Question, parse_bank


_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aV1sAAAAASUVORK5CYII="
)
_PAYLOAD = 'TEXTO_PRIVADO & <script>alert("oi")</script> ]]>\nOutra linha\n\nAção "útil".'
_ALT = 'Ilustração "ótima" & <img onerror="alert(1)">'
_SHORT = r"PADRAO_SECRETO*\*"
_NUMERIC = "9876543.25"
_FEEDBACK = 'FEEDBACK_SECRETO <b>literal</b> & ]]>'


def _answer(text: str, fraction: str, feedback: str = _FEEDBACK) -> Answer:
    return Answer(text=text, value=None, tolerance=None, fraction=fraction, feedback=feedback)


def _bank() -> Bank:
    common = dict(
        category=("Ciências & Letras", "Seção <especial>"),
        name='NOME_PRIVADO "Questão" & <b>literal</b>',
        text=_PAYLOAD,
        points="2.5",
        penalty="0.25",
        tags=("TAG & literal", "Revisão <2026>"),
        feedback=_FEEDBACK,
        image=None,
        case_sensitive=False,
        shuffle=True,
    )
    single = Question(
        **common,
        id="qsingle",
        type="single_choice",
        answers=(_answer('ALTERNATIVA & <img src="x" onerror="bad()"> ]]>', "100"),
                 _answer("Outra alternativa", "-50")),
    )
    image = ImageAsset(
        filename=sha256(_PNG).hexdigest() + ".png",
        alt=_ALT,
        data=_PNG,
        width=1,
        height=1,
        sha256=sha256(_PNG).hexdigest(),
    )
    single = replace(single, image=image, shuffle=False)
    multiple = replace(
        single,
        id="qmultiple",
        type="multiple_choice",
        image=None,
        answers=(_answer("Primeira positiva", "50"), _answer("Segunda positiva", "50"),
                 _answer("Negativa", "-100")),
        shuffle=True,
    )
    truefalse = replace(
        single,
        id="qboolean",
        type="truefalse",
        category=("Outra categoria",),
        image=None,
        answers=(_answer("false", "100"), _answer("true", "0")),
    )
    short = replace(
        truefalse,
        id="qshort",
        type="shortanswer",
        case_sensitive=True,
        answers=(_answer(_SHORT, "100"), _answer("OUTRO_PADRAO_SECRETO", "50")),
    )
    numeric = replace(
        single,
        id="qnumeric",
        type="numerical",
        image=None,
        answers=(Answer(text=None, value=_NUMERIC, tolerance="0.125", fraction="100", feedback=_FEEDBACK),),
    )
    return Bank(title='TITULO_PRIVADO </title><script>bad()</script> & ação',
                questions=(single, multiple, truefalse, short, numeric))


def _clean_bank(points: tuple[str, ...] = ("1",)) -> Bank:
    """Banco validado sem marcação, espaços externos ou ajustes do Moodle."""
    data = {
        "schema_version": 1,
        "title": "Revisão",
        "questions": [
            {
                "id": f"q{index}",
                "type": "single_choice",
                "category": ["Exemplo"],
                "name": "Questão de revisão",
                "text": "Selecione a alternativa.",
                "points": value,
                "penalty": "0.25",
                "answers": [{"text": "Primeira", "fraction": "100"},
                            {"text": "Segunda", "fraction": "0"}],
            }
            for index, value in enumerate(points, 1)
        ],
    }
    return parse_bank(json.dumps(data).encode("utf-8"), base_dir=Path("."))


class _HTML(HTMLParser):
    def __init__(self, value: str):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text: list[str] = []
        self.feed(value)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


class MoodleXMLTests(unittest.TestCase):
    def setUp(self):
        self.bank = _bank()
        self.output = moodle_xml(self.bank)
        self.root = ET.fromstring(self.output)
        self.questions = {node.findtext("idnumber"): node
                          for node in self.root.findall("question") if node.get("type") != "category"}

    def test_document_is_utf8_xml_and_deterministic(self):
        self.assertTrue(self.output.startswith(b"<?xml "))
        self.assertFalse(self.output.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(self.root.tag, "quiz")
        self.assertEqual(self.output, moodle_xml(self.bank))
        self.assertEqual(len(self.questions), 5)

    def test_category_markers_follow_path_changes_including_return(self):
        sequence = []
        for item in self.root.findall("question"):
            if item.get("type") == "category":
                sequence.append(item.findtext("category/text"))
            else:
                sequence.append(item.findtext("idnumber"))
        self.assertEqual(sequence, [
            "$course$/Ciências & Letras/Seção <especial>", "qsingle", "qmultiple",
            "$course$/Outra categoria", "qboolean", "qshort",
            "$course$/Ciências & Letras/Seção <especial>", "qnumeric",
        ])

    def test_common_fields_are_preserved_and_html_is_not_interpreted(self):
        for question in self.bank.questions:
            output = self.questions[question.id]
            self.assertEqual(output.findtext("name/text"), question.name)
            self.assertEqual(output.findtext("defaultgrade"), question.points)
            self.assertEqual(output.findtext("penalty"), question.penalty)
            self.assertEqual([node.text for node in output.findall("tags/tag/text")], list(question.tags))
            self.assertEqual(output.find("questiontext").get("format"), "html")
            fragment = _HTML(output.findtext("questiontext/text"))
            self.assertNotIn("script", [tag for tag, _ in fragment.tags])
            self.assertIn('<script>alert("oi")</script> ]]>', "".join(fragment.text))
            self.assertIn("br", [tag for tag, _ in fragment.tags])
            feedback = _HTML(output.findtext("generalfeedback/text"))
            self.assertIn(_FEEDBACK, "".join(feedback.text))
            self.assertNotIn("b", [tag for tag, _ in feedback.tags])

    def test_image_is_one_embedded_png_with_stable_pluginfile_reference(self):
        question = self.questions["qsingle"]
        asset = self.bank.questions[0].image
        files = question.findall("questiontext/file")
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].attrib, {"name": asset.filename, "path": "/", "encoding": "base64"})
        self.assertEqual(base64.b64decode(files[0].text, validate=True), _PNG)
        fragment = _HTML(question.findtext("questiontext/text"))
        images = [attrs for tag, attrs in fragment.tags if tag == "img"]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["src"], "@@PLUGINFILE@@/" + asset.filename)
        self.assertEqual(images[0]["alt"], _ALT)
        self.assertFalse(any(name.startswith("on") for name in images[0]))
        for other in ("qmultiple", "qboolean", "qshort", "qnumeric"):
            self.assertEqual(self.questions[other].findall("questiontext/file"), [])

    def test_single_and_multiple_choice_fields_and_fractions(self):
        for identifier, single, shuffle in (("qsingle", "true", "0"), ("qmultiple", "false", "1")):
            output = self.questions[identifier]
            self.assertEqual(output.get("type"), "multichoice")
            self.assertEqual(output.findtext("single"), single)
            self.assertEqual(output.findtext("shuffleanswers"), shuffle)
            self.assertEqual(output.findtext("answernumbering"), "abc")
            for field in ("correctfeedback", "partiallycorrectfeedback", "incorrectfeedback"):
                self.assertIsNotNone(output.find(field + "/text"))
                self.assertEqual(output.find(field).get("format"), "html")
                self.assertFalse(output.findtext(field + "/text"))
            source = next(question for question in self.bank.questions if question.id == identifier)
            for answer, compiled in zip(source.answers, output.findall("answer")):
                self.assertEqual(compiled.get("fraction"), answer.fraction)
                self.assertEqual(compiled.get("format"), "html")
                self.assertEqual("".join(_HTML(compiled.findtext("text")).text), answer.text)
                self.assertEqual("".join(_HTML(compiled.findtext("feedback/text")).text), answer.feedback)

    def test_truefalse_tokens_are_plain_and_not_paragraphs(self):
        output = self.questions["qboolean"]
        self.assertEqual(output.get("type"), "truefalse")
        self.assertEqual([(node.findtext("text"), node.get("fraction")) for node in output.findall("answer")],
                         [("false", "100"), ("true", "0")])

    def test_shortanswer_preserves_patterns_and_case_sensitivity(self):
        output = self.questions["qshort"]
        self.assertEqual(output.get("type"), "shortanswer")
        self.assertEqual(output.findtext("usecase"), "1")
        self.assertEqual(output.findtext("answer/text"), _SHORT)
        self.assertEqual(output.find("answer").get("format"), "plain_text")
        insensitive = replace(self.bank.questions[3], case_sensitive=False)
        root = ET.fromstring(moodle_xml(Bank(title="Teste", questions=(insensitive,))))
        self.assertEqual(root.findtext("question[@type='shortanswer']/usecase"), "0")

    def test_direct_xml_text_preserves_internal_cr_and_crlf_after_parsing(self):
        name = "Nome\rinterno\r\ncom linhas & entidade literal &#13;"
        tags = ("Tag\rinterna", "Tag\r\ncom linhas", "Entidade literal &#13;")
        patterns = ("AB\rCD", "EF\r\nGH", "IJ&#13;KL")
        question = replace(
            self.bank.questions[3],
            name=name,
            tags=tags,
            answers=tuple(_answer(pattern, "100") for pattern in patterns),
        )
        output = moodle_xml(Bank(title="Quebras de linha", questions=(question,)))
        # Um consumidor XML independente recebe CR como CR, sem a normalização
        # obrigatória para LF aplicada a CR literal no documento.
        parsed = ET.fromstring(output).find("question[@type='shortanswer']")
        self.assertEqual(parsed.findtext("name/text"), name)
        self.assertEqual(tuple(node.text for node in parsed.findall("tags/tag/text")), tags)
        self.assertEqual(tuple(node.findtext("text") for node in parsed.findall("answer")), patterns)
        self.assertNotIn(b"\r", output)
        self.assertIn(b"AB&#13;CD", output)
        self.assertIn(b"EF&#13;\nGH", output)
        self.assertIn(b"IJ&amp;#13;KL", output)

    def test_numerical_values_and_tolerances_are_not_formatted_or_rounded(self):
        output = self.questions["qnumeric"]
        self.assertEqual(output.get("type"), "numerical")
        self.assertEqual(output.findtext("answer/text"), _NUMERIC)
        self.assertEqual(output.findtext("answer/tolerance"), "0.125")
        self.assertEqual(output.findtext("showunits"), "3")
        self.assertEqual(output.findtext("unitgradingtype"), "0")
        self.assertEqual(output.findall("units/unit"), [])


class ReviewHTMLTests(unittest.TestCase):
    def setUp(self):
        self.bank = _bank()

    def test_both_documents_are_static_local_and_escape_every_html_context(self):
        for include_answers in (False, True):
            value = review_html(self.bank, include_answers=include_answers)
            parsed = _HTML(value)
            tag_names = [tag for tag, _ in parsed.tags]
            for forbidden in ("script", "form", "input", "iframe", "object", "embed", "link", "base"):
                self.assertNotIn(forbidden, tag_names)
            self.assertEqual(tag_names.count("article"), 5)
            self.assertEqual(tag_names.count("img"), 1)
            for tag, attrs in parsed.tags:
                self.assertFalse(any(name.startswith("on") for name in attrs))
                if "src" in attrs:
                    self.assertTrue(attrs["src"].startswith("data:image/png;base64,"))
            csp = [attrs["content"] for tag, attrs in parsed.tags
                   if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy"]
            self.assertEqual(len(csp), 1)
            self.assertIn("default-src 'none'", csp[0])
            self.assertIn("img-src data:", csp[0])
            image = next(attrs for tag, attrs in parsed.tags if tag == "img")
            self.assertEqual(image["alt"], _ALT)
            self.assertEqual(base64.b64decode(image["src"].split(",", 1)[1], validate=True), _PNG)
            text = "".join(parsed.text)
            self.assertIn(self.bank.title, text)
            self.assertIn('<script>alert("oi")</script> ]]>', text)
            self.assertIn('ALTERNATIVA & <img src="x" onerror="bad()"> ]]>', text)
            self.assertIn("Verdadeiro", text)
            self.assertIn("Falso", text)
            self.assertIn("@media print", value)
            self.assertEqual(value, review_html(self.bank, include_answers=include_answers))

    def test_student_has_choices_without_hidden_answers_weights_or_feedback(self):
        value = review_html(self.bank, include_answers=False)
        text = "".join(_HTML(value).text)
        self.assertIn("Caderno do aluno", text)
        for forbidden in (_SHORT, "OUTRO_PADRAO_SECRETO", _NUMERIC, "0.125", "FEEDBACK_SECRETO",
                          "Fração:", "Gabarito e pesos", "Penalidade no Moodle"):
            self.assertNotIn(forbidden, value)
        self.assertEqual(value.count('class="response-space"'), 2)
        self.assertIn("Primeira positiva", text)
        self.assertIn("Negativa", text)

    def test_teacher_visibly_contains_all_grading_fields_and_patterns(self):
        value = review_html(self.bank, include_answers=True)
        text = "".join(_HTML(value).text)
        for required in ("Caderno docente — contém gabarito", _SHORT, _NUMERIC, "0.125", _FEEDBACK,
                         "Fração: -100%", "Penalidade no Moodle", "Embaralhar alternativas no Moodle",
                         "Distinguir maiúsculas no Moodle", "Padrões de resposta do Moodle"):
            self.assertIn(required, text)
        self.assertNotIn('class="response-space"', value)


class SafeReportTests(unittest.TestCase):
    def test_report_contains_counts_grading_policy_and_warnings_without_bank_content(self):
        bank = _bank()
        report = report_dict(bank)
        self.assertEqual(report["summary"], {
            "questions": 5,
            "categories": 2,
            "images": 1,
            "total_points": "12.5",
            "by_type": {"single_choice": 1, "multiple_choice": 1, "truefalse": 1,
                        "shortanswer": 1, "numerical": 1},
        })
        self.assertEqual(report["grading"]["positive_sum_tolerance"], "0.0001")
        self.assertIn("100", report["grading"]["accepted_fractions"])
        self.assertTrue(report["warnings"])
        for warning in report["warnings"]:
            self.assertEqual(set(warning), {"code", "path", "message", "severity"})
        markdown = report_markdown(bank)
        self.assertIn("0.0001", markdown)
        self.assertIn("pesos fornecidos são mantidos", markdown)
        for serialized in (json.dumps(report, ensure_ascii=False), markdown):
            for secret in ("TITULO_PRIVADO", "NOME_PRIVADO", "TEXTO_PRIVADO", "ALTERNATIVA",
                           _SHORT, "OUTRO_PADRAO_SECRETO", _NUMERIC, "FEEDBACK_SECRETO"):
                self.assertNotIn(secret, serialized)
        self.assertEqual(report, report_dict(bank))
        self.assertEqual(markdown, report_markdown(bank))

    def test_zero_warnings_are_explicit(self):
        bank = _clean_bank()
        self.assertEqual(report_dict(bank)["warnings"], [])
        self.assertIn("Nenhum aviso", report_markdown(bank))

    def test_reports_previews_and_bundle_ignore_external_decimal_precision(self):
        bank = _clean_bank(("1.2345678", "999.9999999"))

        def outputs():
            return {
                "questions.xml": moodle_xml(bank),
                "teacher.html": review_html(bank, include_answers=True).encode("utf-8"),
                "student.html": review_html(bank, include_answers=False).encode("utf-8"),
                "report.json": json_bytes(report_dict(bank)),
                "report.md": report_markdown(bank).encode("utf-8"),
                "package.zip": bundle_bytes(bank),
            }

        with localcontext() as context:
            context.prec = 64
            expected = outputs()
        for precision in (1, 2):
            with self.subTest(precision=precision), localcontext() as context:
                context.prec = precision
                self.assertEqual(report_dict(bank)["summary"]["total_points"], "1001.2345677")
                self.assertEqual(outputs(), expected)


if __name__ == "__main__":
    unittest.main()
