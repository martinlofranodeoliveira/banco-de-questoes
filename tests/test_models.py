"""Domain invariants and rejection of ambiguous or unsafe JSON."""

from dataclasses import FrozenInstanceError
from decimal import localcontext
import json
from pathlib import Path
import tempfile
import unittest

from banco_questoes.models import (
    MAX_JSON_BYTES,
    MOODLE_FRACTIONS,
    ValidationError,
    bank_diagnostics,
    load_bank,
    parse_bank,
    validate_bank,
)


def question(**changes):
    result = {
        "id": "item_1",
        "type": "single_choice",
        "category": ["Álgebra", "Operações"],
        "name": "Item sintético",
        "text": "Quanto é 1 + 1? <texto simples>",
        "answers": [{"text": "2", "fraction": "100"}, {"text": "3", "fraction": "0"}],
    }
    result.update(changes)
    return result


def encode(*questions, **changes):
    result = {"schema_version": 1, "title": "Banco sintético", "questions": list(questions) or [question()]}
    result.update(changes)
    return json.dumps(result, ensure_ascii=True).encode("utf-8")


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)

    def parse(self, *questions, **changes):
        return parse_bank(encode(*questions, **changes), base_dir=self.base)

    def assertInvalid(self, data, code, path=None):
        with self.assertRaises(ValidationError) as caught:
            parse_bank(data, base_dir=self.base)
        matching = [item for item in caught.exception.diagnostics if item.code == code]
        self.assertTrue(matching, caught.exception.diagnostics)
        if path is not None:
            self.assertIn(path, [item.path for item in matching])
        return caught.exception

    def test_defaults_immutable_model_and_text_preservation(self):
        bank = self.parse(question(text="  A & B\nC < D  ", tags=["geometria"]))
        item = bank.questions[0]
        self.assertEqual(item.text, "  A & B\nC < D  ")
        self.assertEqual(item.category, ("Álgebra", "Operações"))
        self.assertEqual((item.points, item.penalty, item.case_sensitive, item.shuffle), ("1", "0.3333333", False, True))
        self.assertEqual(item.tags, ("geometria",))
        self.assertIsNone(item.answers[0].value)
        with self.assertRaises(FrozenInstanceError):
            item.name = "mudança"
        self.assertEqual(validate_bank(encode(), base_dir=self.base), ())

    def test_all_five_types_and_explicit_zero_tolerance(self):
        cases = [
            question(),
            question(id="multiple", type="multiple_choice", answers=[{"text": "a", "fraction": "50"}, {"text": "b", "fraction": "50"}, {"text": "c", "fraction": "-100"}]),
            question(id="boolean", type="truefalse", answers=[{"text": "false", "fraction": "100"}, {"text": "true", "fraction": "0"}]),
            question(id="short", type="shortanswer", case_sensitive=True, answers=[{"text": "  Padrão\\*  ", "fraction": "100", "feedback": "feedback"}]),
            question(id="number", type="numerical", answers=[{"value": "12345678.1234567", "tolerance": "0", "fraction": "100"}]),
        ]
        bank = self.parse(*cases)
        self.assertEqual(len(bank.questions), 5)
        self.assertEqual(bank.questions[-1].answers[0].value, "12345678.1234567")
        self.assertEqual(bank.questions[-1].answers[0].tolerance, "0")
        self.assertTrue(bank.questions[-2].case_sensitive)
        self.assertEqual([d.code for d in bank_diagnostics(bank)], ["moodle.trim", "numerical.engine"])

    def test_fractions_are_explicit_official_percentages(self):
        self.assertEqual(len(MOODLE_FRACTIONS), 41)
        for value in ("-100", "-83.33333", "0", "11.11111", "14.28571", "33.33333", "66.66667", "100"):
            self.assertIn(value, MOODLE_FRACTIONS)
        for value in ("33.333333", "6.25", "0.5", "-101"):
            with self.subTest(value=value):
                self.assertInvalid(encode(question(answers=[{"text": "a", "fraction": "100"}, {"text": "b", "fraction": value}])), "fraction.option", "questions[0].answers[1].fraction")

    def test_multiple_choice_rounding_is_exact_and_preserved(self):
        item = question(type="multiple_choice", answers=[{"text": str(i), "fraction": "33.33333"} for i in range(3)] + [{"text": "penalizada", "fraction": "-100"}])
        with localcontext() as context:
            context.prec = 1
            bank = self.parse(item)
            diagnostics = bank_diagnostics(bank)
        self.assertEqual([a.fraction for a in bank.questions[0].answers[:3]], ["33.33333"] * 3)
        self.assertEqual([d.code for d in diagnostics], ["multiple_choice.rounding"])
        self.assertIn("0.0001", diagnostics[0].message)
        item["answers"][0]["fraction"] = "40"
        self.assertInvalid(encode(item), "multiple_choice.sum")

    def test_shortanswer_wildcards_respect_escapes(self):
        patterns = [r"prefix*", r"escaped\*", r"backslash\\*", r"plain"]
        item = question(type="shortanswer", answers=[{"text": pattern, "fraction": "100"} for pattern in patterns])
        diagnostics = bank_diagnostics(self.parse(item))
        self.assertEqual([d.path for d in diagnostics], ["questions[0].answers[0].text", "questions[0].answers[2].text"])

    def test_shortanswer_rejects_cr_and_crlf_but_accepts_lf_and_tab(self):
        for pattern in ("AB\rCD", "AB\r\nCD"):
            with self.subTest(pattern=repr(pattern)):
                item = question(type="shortanswer", answers=[{"text": pattern, "fraction": "100"}])
                exception = self.assertInvalid(encode(item), "shortanswer.carriage_return", "questions[0].answers[0].text")
                self.assertNotIn("AB", str(exception))
                self.assertNotIn("CD", str(exception))
        patterns = ["AB\nCD", "AB\tCD"]
        bank = self.parse(*[question(id=f"control{i}", type="shortanswer", answers=[{"text": pattern, "fraction": "100"}]) for i, pattern in enumerate(patterns)])
        self.assertEqual([q.answers[0].text for q in bank.questions], patterns)
        self.assertEqual(bank_diagnostics(bank), ())

    def test_name_carriage_return_is_preserved_with_consumer_warning(self):
        bank = self.parse(question(name="Nome\rPrivado"))
        self.assertEqual(bank.questions[0].name, "Nome\rPrivado")
        diagnostics = bank_diagnostics(bank)
        self.assertEqual([(d.code, d.path) for d in diagnostics], [("moodle.name_carriage_return", "questions[0].name")])
        self.assertNotIn("Privado", diagnostics[0].message)
        self.assertEqual(diagnostics[0].severity, "warning")

    def test_moodle_trim_and_markup_warnings_follow_actual_xml_boundaries(self):
        item = question(
            type="shortanswer",
            name=" <b>nome privado</b> ",
            text=" enunciado privado ",
            category=[" categoria ", "<i>subcategoria"],
            tags=[" tagprivada ", "\u00a0espaço Unicode\u00a0"],
            feedback=" feedback privado ",
            answers=[{"text": " resposta privada ", "fraction": "100", "feedback": " feedback resposta "}],
        )
        bank = self.parse(item)
        diagnostics = bank_diagnostics(bank)
        trim_paths = {d.path for d in diagnostics if d.code == "moodle.trim"}
        self.assertEqual(trim_paths, {"questions[0].name", "questions[0].category[0]", "questions[0].tags[0]", "questions[0].answers[0].text"})
        markup_paths = {d.path for d in diagnostics if d.code == "moodle.name_markup"}
        self.assertEqual(markup_paths, {"questions[0].name", "questions[0].category[1]"})
        self.assertEqual(bank.questions[0].answers[0].text, " resposta privada ")
        self.assertEqual(bank.questions[0].name, " <b>nome privado</b> ")
        messages = " ".join(d.message for d in diagnostics)
        for private in ("nome privado", "resposta privada", "enunciado privado", "tagprivada"):
            self.assertNotIn(private, messages)
        # Plain text is wrapped in <p> in the HTML-bearing XML fields;
        # getpath's trim therefore does not touch these original spaces.
        choices = self.parse(question(text=" enunciado ", feedback=" feedback ", answers=[{"text": " alternativa ", "fraction": "100", "feedback": " feedback "}, {"text": " outra ", "fraction": "0"}]))
        self.assertFalse(any(d.code == "moodle.trim" for d in bank_diagnostics(choices)))
        # PARAM_TEXT leaves entities untouched; do not pretend that its
        # strip_tags operation decodes them, or flag Unicode spaces as ASCII.
        untouched = self.parse(question(name="A &amp; B < C", tags=["\u00a0tag\u00a0"]))
        self.assertFalse(any(d.code in {"moodle.trim", "moodle.name_markup"} for d in bank_diagnostics(untouched)))

    def test_moodle_tag_cleanup_discard_and_collision_warnings_preserve_input(self):
        tags = ["<>", "A  B", "A B", "Tag", "tag", "A\tB", "AB", "0"]
        bank = self.parse(question(tags=tags))
        diagnostics = bank_diagnostics(bank)
        paths = lambda code: {d.path for d in diagnostics if d.code == code}
        self.assertEqual(paths("moodle.tag_normalization"), {"questions[0].tags[0]", "questions[0].tags[1]", "questions[0].tags[5]"})
        self.assertEqual(paths("moodle.tag_discard"), {"questions[0].tags[0]", "questions[0].tags[7]"})
        self.assertEqual(paths("moodle.tag_collision"), {"questions[0].tags[2]", "questions[0].tags[4]", "questions[0].tags[6]"})
        self.assertEqual(bank.questions[0].tags, tuple(tags))
        self.assertTrue(all(d.severity == "warning" for d in diagnostics))
        # The report locates the source field but never quotes its tag value.
        self.assertTrue(all("<>" not in d.message and "A  B" not in d.message and "Tag" not in d.message for d in diagnostics))

    def test_moodle_tag_unicode_scope_uses_lower_without_casefold(self):
        ordinary = self.parse(question(tags=["Geometria", "matemática", "Álgebra", "ensino médio", "2026", "Straße", "STRASSE"]))
        self.assertFalse(any(d.code.startswith("moodle.tag_") for d in bank_diagnostics(ordinary)))
        bank = self.parse(question(tags=["Álgebra", "álgebra", "A\u00a0B", "A B"]))
        diagnostics = bank_diagnostics(bank)
        self.assertEqual({d.path for d in diagnostics if d.code == "moodle.tag_collision"}, {"questions[0].tags[1]", "questions[0].tags[3]"})
        self.assertEqual([d.path for d in diagnostics if d.code == "moodle.tag_unicode_space"], ["questions[0].tags[2]"])
        self.assertTrue(all("pode" in d.message for d in diagnostics if d.code == "moodle.tag_collision"))

    def test_moodle_penalty_normalization_exact_bounds_ignore_decimal_context(self):
        values = ["0.3333333", "0.333333", "0.3283333", "0.3283334", "0.3383332", "0.3383333", "0", "1"]
        bank = self.parse(*[question(id=f"p{i}", penalty=value) for i, value in enumerate(values)])
        with localcontext() as context:
            context.prec = 1
            diagnostics = bank_diagnostics(bank)
        warning_paths = {d.path for d in diagnostics if d.code == "moodle.penalty_normalization"}
        self.assertEqual(warning_paths, {"questions[1].penalty", "questions[3].penalty", "questions[4].penalty"})
        self.assertEqual([q.penalty for q in bank.questions], values)
        self.assertTrue(all(d.severity == "warning" for d in diagnostics))

    def test_rejects_duplicates_unknowns_and_untrusted_diagnostic_echo(self):
        secret = "GABARITO_SECRETO /synthetic-private/item"
        data = encode().replace(b'"title": "Banco sint\\u00e9tico"', b'"title": "a", "title": "b"')
        self.assertInvalid(data, "json.duplicate_key", "title")
        nested = encode().replace(b'"fraction": "100"', b'"fraction": "100", "fraction": "0"')
        self.assertInvalid(nested, "json.duplicate_key", "questions[0].answers[0].fraction")
        item = question()
        item[secret] = {secret: secret}
        exception = self.assertInvalid(encode(item), "schema.unknown", "questions[0]")
        self.assertNotIn(secret, str(exception))
        bad_path = question(image={"path": secret, "alt": "desenho"})
        exception = self.assertInvalid(encode(bad_path), "image.file")
        self.assertNotIn(secret, str(exception))
        self.assertNotIn(str(self.base), str(exception))

    def test_json_encoding_syntax_and_size(self):
        for data, code in [
            (b"\xef\xbb\xbf" + encode(), "json.bom"),
            (b"\xff", "json.utf8"),
            (b'{"secret": "sensitive",}', "json.syntax"),
            (b'{"schema_version": NaN}', "json.nonfinite"),
            (b'{"schema_version": Infinity}', "json.nonfinite"),
            (b" " * (MAX_JSON_BYTES + 1), "json.size"),
            (b"[" * 100 + b"0" + b"]" * 100, "json.depth"),
        ]:
            with self.subTest(code=code):
                exception = self.assertInvalid(data, code)
                self.assertNotIn("sensitive", str(exception))

    def test_schema_rejects_bool_coercion_missing_and_wrong_shapes(self):
        for changes, code in [
            ({"schema_version": True}, "schema.version"),
            ({"questions": {}}, "questions.count"),
            ({"questions": []}, "questions.count"),
            ({"title": None}, "schema.string"),
        ]:
            with self.subTest(changes=changes):
                self.assertInvalid(encode(**changes), code)
        for changes, code in [
            ({"shuffle": 1}, "schema.boolean"),
            ({"points": True}, "decimal.syntax"),
            ({"penalty": 0.1}, "decimal.syntax"),
            ({"case_sensitive": False}, "question.option"),
            ({"type": "essay"}, "question.type"),
            ({"id": "1number"}, "question.id"),
            ({"tags": ["tag", "tag"]}, "tags.duplicate"),
            ({"tags": ["tag"] * 21}, "tags.count"),
            ({"answers": []}, "answers.count"),
            ({"answers": [None, None]}, "schema.object"),
        ]:
            with self.subTest(changes=changes):
                self.assertInvalid(encode(question(**changes)), code)
        item = question()
        del item["name"]
        self.assertInvalid(encode(item), "schema.required", "questions[0].name")
        self.assertInvalid(encode(question(), question()), "question.duplicate_id", "questions[1].id")

    def test_text_and_category_limits_xml_characters_and_no_trimming(self):
        self.parse(question(name="n" * 200, text="x" * 10000, feedback="f" * 10000, category=["c" * 100] * 8, tags=[f"tag{i}" for i in range(20)]))
        for changes, code in [
            ({"name": "n" * 201}, "string.length"),
            ({"text": "x" * 10001}, "string.length"),
            ({"text": " \n\t "}, "string.blank"),
            ({"text": "\x01"}, "string.xml"),
            ({"text": "\x7f"}, "string.xml"),
            ({"text": "\x85"}, "string.xml"),
            ({"text": "\ud800"}, "string.xml"),
            ({"text": "\uffff"}, "string.xml"),
            ({"category": ["a/b"]}, "category.segment"),
            ({"category": [".."]}, "category.segment"),
            ({"category": ["a\nb"]}, "category.segment"),
            ({"category": [""]}, "string.length"),
            ({"category": "a/b"}, "category.segments"),
            ({"category": ["a"] * 9}, "category.segments"),
        ]:
            with self.subTest(changes=changes):
                self.assertInvalid(encode(question(**changes)), code)
        self.assertEqual(self.parse(question(name=" name ")).questions[0].name, " name ")
        self.parse(question(text="Tab\tLinha\nRetorno\rAcento á Emoji 😀"))

    def test_decimal_limits_and_significant_digits(self):
        self.parse(question(points="1000.0000000", penalty="1.0000000"))
        for changes, code in [
            ({"points": "0"}, "decimal.range"),
            ({"points": "1000.0000001"}, "decimal.range"),
            ({"penalty": "-0.1"}, "decimal.range"),
            ({"penalty": "0.12345678"}, "decimal.places"),
            ({"points": "1e2"}, "decimal.syntax"),
            ({"points": "1,2"}, "decimal.syntax"),
            ({"points": "NaN"}, "decimal.syntax"),
            ({"points": "Infinity"}, "decimal.syntax"),
        ]:
            with self.subTest(changes=changes):
                self.assertInvalid(encode(question(**changes)), code)
        for value, tolerance, code in [
            ("123456789.1234567", "0", "decimal.significant"),
            ("0.12345678", "0", "decimal.places"),
            ("1", "-1", "decimal.range"),
            ("1", "1000000000.1", "decimal.range"),
        ]:
            with self.subTest(value=value, tolerance=tolerance):
                self.assertInvalid(encode(question(type="numerical", answers=[{"value": value, "tolerance": tolerance, "fraction": "100"}])), code)

    def test_moodle_reserved_top_category_is_rejected_without_rewriting(self):
        for segment in ("top", " top "):
            with self.subTest(segment=segment):
                self.assertInvalid(encode(question(category=["disciplina", segment])), "category.reserved", "questions[0].category[1]")
        bank = self.parse(question(category=["Top", "topic", "topologia"]))
        self.assertEqual(bank.questions[0].category, ("Top", "topic", "topologia"))

    def test_type_specific_grade_invariants(self):
        cases = [
            ("single_choice", [{"text": "a", "fraction": "100"}, {"text": "b", "fraction": "100"}], "single_choice.grades"),
            ("single_choice", [{"text": "a", "fraction": "100"}, {"text": "b", "fraction": "50"}], "single_choice.grades"),
            ("multiple_choice", [{"text": "a", "fraction": "100"}, {"text": "b", "fraction": "0"}], "multiple_choice.signs"),
            ("truefalse", [{"text": "verdadeiro", "fraction": "100"}, {"text": "false", "fraction": "0"}], "truefalse.answers"),
            ("shortanswer", [{"text": "a", "fraction": "50"}], "answers.grades"),
            ("shortanswer", [{"text": "a", "fraction": "100"}, {"text": "b", "fraction": "-10"}], "answers.grades"),
            ("numerical", [{"value": "1", "tolerance": "0", "fraction": "-100"}], "answers.grades"),
        ]
        for kind, answers, code in cases:
            with self.subTest(kind=kind, code=code):
                self.assertInvalid(encode(question(type=kind, answers=answers)), code)
        self.assertInvalid(encode(question(type="shortanswer", shuffle=False, answers=[{"text": "a", "fraction": "100"}])), "question.option")

    def test_question_and_answer_count_bounds(self):
        self.parse(*[question(id=f"q{i}") for i in range(1000)])
        self.assertInvalid(encode(*[question(id=f"q{i}") for i in range(1001)]), "questions.count")
        self.assertInvalid(encode(question(answers=[{"text": "a", "fraction": "100"}] + [{"text": "b", "fraction": "0"}] * 20)), "answers.count")

    def test_load_bank_and_validate_return_localized_errors(self):
        file = self.base / "bank.json"
        file.write_bytes(encode())
        self.assertEqual(load_bank(file), self.parse())
        data = encode(question(points="invalid"))
        diagnostics = validate_bank(data, base_dir=self.base)
        self.assertIn("questions[0].points", [item.path for item in diagnostics])
        file.write_bytes(b" " * (MAX_JSON_BYTES + 1))
        with self.assertRaises(ValidationError) as caught:
            load_bank(file)
        self.assertEqual(caught.exception.diagnostics[0].code, "json.size")


if __name__ == "__main__":
    unittest.main()
