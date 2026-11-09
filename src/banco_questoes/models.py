"""Closed JSON v1 schema and immutable compiler inputs.

Decimal strings are preserved. Arithmetic uses Decimal, with no float coercion,
grade inference or redistribution. The fraction table below is compatibility
data independently transcribed from the public Moodle interface, not GPL code.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
import json
from pathlib import Path
import re
from typing import Any

MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_QUESTIONS = 1000
MAX_ANSWERS = 20
MOODLE_REVISION = "c0690bbc765fccacd4956452cbff3f6aacad77c5"
FRACTION_SOURCE_URL = f"https://github.com/moodle/moodle/blob/{MOODLE_REVISION}/question/engine/bank.php#L379-L446"
FRACTION_DECIMAL_PLACES = 5
POSITIVE_SUM_TOLERANCE = Decimal("0.0001")
_POSITIVE_FRACTIONS = (
    "5", "10", "11.11111", "12.5", "14.28571", "16.66667", "20", "25", "30",
    "33.33333", "40", "50", "60", "66.66667", "70", "75", "80", "83.33333", "90", "100",
)
MOODLE_FRACTIONS = tuple(f"-{value}" for value in reversed(_POSITIVE_FRACTIONS)) + ("0",) + _POSITIVE_FRACTIONS
_FRACTION_VALUES = frozenset(Decimal(value) for value in MOODLE_FRACTIONS)
_DECIMAL_RE = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")
_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,99}\Z", re.ASCII)
_TYPES = frozenset({"single_choice", "multiple_choice", "truefalse", "shortanswer", "numerical"})
_QUESTION_REQUIRED = frozenset({"id", "type", "category", "name", "text", "answers"})
_QUESTION_OPTIONAL = frozenset({"points", "penalty", "tags", "feedback", "image", "case_sensitive", "shuffle"})
_KNOWN_KEYS = _QUESTION_REQUIRED | _QUESTION_OPTIONAL | {"schema_version", "title", "questions", "value", "tolerance", "fraction", "path", "alt"}


@dataclass(frozen=True, slots=True)
class Answer:
    text: str | None
    value: str | None
    tolerance: str | None
    fraction: str
    feedback: str


@dataclass(frozen=True, slots=True)
class ImageAsset:
    filename: str
    alt: str
    data: bytes
    width: int
    height: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    type: str
    category: tuple[str, ...]
    name: str
    text: str
    points: str
    penalty: str
    tags: tuple[str, ...]
    feedback: str
    answers: tuple[Answer, ...]
    image: ImageAsset | None
    case_sensitive: bool
    shuffle: bool


@dataclass(frozen=True, slots=True)
class Bank:
    title: str
    questions: tuple[Question, ...]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    path: str
    message: str
    severity: str = "error"


class ValidationError(ValueError):
    def __init__(self, diagnostics: tuple[Diagnostic, ...]) -> None:
        self.diagnostics = tuple(diagnostics)
        # Never pass original parser/OS exceptions (which can expose content).
        super().__init__("Banco inválido: " + "; ".join(f"{item.path}: {item.message}" for item in self.diagnostics))


class _Pairs(list):
    """Keep duplicate object keys until their logical location is known."""


def _path(parent: str, key: str) -> str:
    safe = key if key in _KNOWN_KEYS else "[campo]"
    return f"{parent}.{safe}" if parent else safe


def _error(code: str, path: str, message: str) -> ValidationError:
    return ValidationError((Diagnostic(code, path or "$", message),))


def _positive_sum(numbers: list[Decimal]) -> Decimal:
    # Library callers may alter their thread's decimal context. Fractions have
    # at most 7 places and there are at most 20, so this precision is ample.
    with localcontext() as context:
        context.prec = 64
        return sum((number for number in numbers if number > 0), Decimal(0))


def _sum_within_tolerance(total: Decimal) -> bool:
    with localcontext() as context:
        context.prec = 64
        return abs(total - Decimal(100)) <= POSITIVE_SUM_TOLERANCE


def _decode_json(data: bytes) -> Any:
    if not isinstance(data, bytes):
        raise _error("json.bytes", "$", "A entrada deve ser bytes UTF-8.")
    if len(data) > MAX_JSON_BYTES:
        raise _error("json.size", "$", "O banco excede o limite de 2 MiB.")
    if data.startswith(b"\xef\xbb\xbf"):
        raise _error("json.bom", "$", "UTF-8 com BOM não é aceito.")
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise _error("json.utf8", "$", "A entrada deve usar UTF-8 válido.") from None

    def reject_constant(_: str) -> None:
        raise _error("json.nonfinite", "$", "JSON não aceita NaN ou infinito.")

    try:
        raw = json.loads(text, object_pairs_hook=_Pairs, parse_constant=reject_constant)
    except json.JSONDecodeError as exc:
        raise _error("json.syntax", "$", f"JSON inválido na linha {exc.lineno}, coluna {exc.colno}.") from None
    except (RecursionError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            raise
        raise _error("json.depth", "$", "A estrutura JSON excede a complexidade aceita.") from None

    def unpack(value: Any, path: str = "", depth: int = 0) -> Any:
        if depth > 32:
            raise _error("json.depth", path, "A estrutura JSON excede a profundidade aceita.")
        if isinstance(value, _Pairs):
            result: dict[str, Any] = {}
            for key, item in value:
                if key in result:
                    raise _error("json.duplicate_key", _path(path, key), "Há uma chave JSON repetida neste objeto.")
                result[key] = unpack(item, _path(path, key), depth + 1)
            return result
        if isinstance(value, list):
            return [unpack(item, f"{path}[{index}]", depth + 1) for index, item in enumerate(value)]
        return value

    return unpack(raw)


class _Validator:
    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []

    def add(self, code: str, path: str, message: str) -> None:
        self.diagnostics.append(Diagnostic(code, path or "$", message))

    def object(self, value: Any, path: str, required: set[str] | frozenset[str], optional: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
        if not isinstance(value, dict):
            self.add("schema.object", path, "Esperado um objeto JSON.")
            return {}
        for key in sorted(required - value.keys()):
            self.add("schema.required", _path(path, key), "Campo obrigatório ausente.")
        if value.keys() - required - optional:
            self.add("schema.unknown", path, "O objeto contém campo desconhecido.")
        return value

    def string(self, value: Any, path: str, *, minimum: int = 0, maximum: int | None = None) -> str:
        if not isinstance(value, str):
            self.add("schema.string", path, "Esperada uma string.")
            return ""
        if len(value) < minimum or (maximum is not None and len(value) > maximum):
            self.add("string.length", path, "O comprimento do texto está fora do limite permitido.")
        if minimum and not value.strip():
            self.add("string.blank", path, "O texto obrigatório não pode conter somente espaços.")
        if any(0x7F <= ord(char) <= 0x9F or not (char in "\t\n\r" or "\x20" <= char <= "\ud7ff" or "\ue000" <= char <= "\ufffd" or "\U00010000" <= char <= "\U0010ffff") for char in value):
            self.add("string.xml", path, "O texto contém controle não permitido ou caractere incompatível com XML 1.0.")
        return value

    def boolean(self, value: Any, path: str) -> bool:
        if type(value) is not bool:
            self.add("schema.boolean", path, "Esperado true ou false.")
            return False
        return value

    def decimal(self, value: Any, path: str, *, minimum: Decimal | None = None, maximum: Decimal | None = None, positive: bool = False, significant: int | None = None, places: int = 7) -> tuple[str, Decimal | None]:
        if not isinstance(value, str) or len(value) > 128 or not _DECIMAL_RE.fullmatch(value):
            self.add("decimal.syntax", path, "Use decimal em string, com ponto, sem expoente ou vírgula.")
            return "0", None
        number = Decimal(value)
        if (minimum is not None and number < minimum) or (maximum is not None and number > maximum) or (positive and number <= 0):
            self.add("decimal.range", path, "O decimal está fora do intervalo permitido.")
        if -number.as_tuple().exponent > places:
            self.add("decimal.places", path, "O decimal excede o limite de casas decimais.")
        if significant is not None and len(number.as_tuple().digits) > significant:
            self.add("decimal.significant", path, "O decimal excede 15 algarismos significativos.")
        return value, number

    def fraction(self, value: Any, path: str) -> tuple[str, Decimal | None]:
        text, number = self.decimal(value, path)
        if number is not None and number not in _FRACTION_VALUES:
            self.add("fraction.option", path, "A fração deve pertencer à tabela publicada do Moodle 4.5.")
        return text, number

    def question(self, value: Any, path: str) -> tuple[Question, dict[str, str] | None]:
        obj = self.object(value, path, _QUESTION_REQUIRED, _QUESTION_OPTIONAL)
        identifier = self.string(obj.get("id"), f"{path}.id", minimum=1, maximum=100)
        if not _ID_RE.fullmatch(identifier):
            self.add("question.id", f"{path}.id", "Use identificador ASCII iniciado por letra, com até 100 caracteres.")
        kind = self.string(obj.get("type"), f"{path}.type")
        if kind not in _TYPES:
            self.add("question.type", f"{path}.type", "Tipo de questão não suportado.")
        category = obj.get("category")
        category_parts: list[str] = []
        if not isinstance(category, list) or not 1 <= len(category) <= 8:
            self.add("category.segments", f"{path}.category", "A categoria deve conter de 1 a 8 segmentos em uma lista.")
        else:
            for index, part in enumerate(category):
                location = f"{path}.category[{index}]"
                part = self.string(part, location, minimum=1, maximum=100)
                if part in {".", ".."} or any(char in part for char in "/\r\n\t"):
                    self.add("category.segment", location, "Segmento de categoria inválido.")
                if part.strip(" \t\r\n") == "top":
                    self.add("category.reserved", location, "Este segmento é reservado pelo Moodle como marcador de categoria e pode omitir um nível; escolha outro nome.")
                category_parts.append(part)
        name = self.string(obj.get("name"), f"{path}.name", minimum=1, maximum=200)
        text = self.string(obj.get("text"), f"{path}.text", minimum=1, maximum=10000)
        feedback = self.string(obj.get("feedback", ""), f"{path}.feedback", maximum=10000)
        points, _ = self.decimal(obj.get("points", "1"), f"{path}.points", positive=True, maximum=Decimal(1000))
        penalty, _ = self.decimal(obj.get("penalty", "0.3333333"), f"{path}.penalty", minimum=Decimal(0), maximum=Decimal(1))
        tags: list[str] = []
        raw_tags = obj.get("tags", [])
        if not isinstance(raw_tags, list) or len(raw_tags) > 20:
            self.add("tags.count", f"{path}.tags", "Use uma lista com no máximo 20 tags.")
        else:
            for index, tag in enumerate(raw_tags):
                tag = self.string(tag, f"{path}.tags[{index}]", minimum=1, maximum=100)
                if tag in tags:
                    self.add("tags.duplicate", f"{path}.tags[{index}]", "As tags devem ser únicas.")
                tags.append(tag)
        case_sensitive = self.boolean(obj.get("case_sensitive", False), f"{path}.case_sensitive")
        shuffle = self.boolean(obj.get("shuffle", True), f"{path}.shuffle")
        if "case_sensitive" in obj and kind != "shortanswer":
            self.add("question.option", f"{path}.case_sensitive", "Este campo se aplica somente a resposta curta.")
        if "shuffle" in obj and kind not in {"single_choice", "multiple_choice"}:
            self.add("question.option", f"{path}.shuffle", "Este campo se aplica somente a escolhas.")
        answers = self.answers(obj.get("answers"), kind, f"{path}.answers")
        image = None
        if obj.get("image") is not None:
            raw_image = self.object(obj["image"], f"{path}.image", {"path", "alt"})
            image = {
                "path": self.string(raw_image.get("path"), f"{path}.image.path", minimum=1),
                "alt": self.string(raw_image.get("alt"), f"{path}.image.alt", minimum=1, maximum=500),
            }
        return Question(identifier, kind, tuple(category_parts), name, text, points, penalty, tuple(tags), feedback, tuple(answers), None, case_sensitive, shuffle), image

    def answers(self, value: Any, kind: str, path: str) -> list[Answer]:
        minimum = 2 if kind in {"single_choice", "multiple_choice", "truefalse"} else 1
        if not isinstance(value, list) or not minimum <= len(value) <= MAX_ANSWERS:
            self.add("answers.count", path, "Quantidade de respostas fora dos limites do tipo de questão.")
            return []
        answers: list[Answer] = []
        fractions: list[Decimal | None] = []
        for index, raw in enumerate(value):
            location = f"{path}[{index}]"
            numerical = kind == "numerical"
            required = {"value", "tolerance", "fraction"} if numerical else {"text", "fraction"}
            obj = self.object(raw, location, required, {"feedback"})
            fraction, number = self.fraction(obj.get("fraction"), f"{location}.fraction")
            fractions.append(number)
            feedback = self.string(obj.get("feedback", ""), f"{location}.feedback", maximum=10000)
            text = value_text = tolerance = None
            if numerical:
                value_text, _ = self.decimal(obj.get("value"), f"{location}.value", significant=15)
                tolerance, _ = self.decimal(obj.get("tolerance"), f"{location}.tolerance", minimum=Decimal(0), maximum=Decimal("1000000000"), significant=15)
            else:
                text = self.string(obj.get("text"), f"{location}.text", minimum=1, maximum=10000)
                if kind == "shortanswer" and "\r" in text:
                    self.add("shortanswer.carriage_return", f"{location}.text", "O Moodle não preserva retorno de carro neste padrão de resposta; use um padrão sem esse caractere.")
            answers.append(Answer(text, value_text, tolerance, fraction, feedback))
        if any(number is None or number not in _FRACTION_VALUES for number in fractions):
            return answers
        grades = [number for number in fractions if number is not None]
        if kind == "single_choice":
            if grades.count(Decimal(100)) != 1 or any(0 < number < 100 for number in grades):
                self.add("single_choice.grades", path, "Escolha única exige exatamente uma fração integral; demais devem ser zero ou negativas.")
        elif kind == "multiple_choice":
            if not any(number > 0 for number in grades) or not any(number < 0 for number in grades):
                self.add("multiple_choice.signs", path, "Escolha múltipla exige ao menos uma fração positiva e uma negativa.")
            total = _positive_sum(grades)
            if not _sum_within_tolerance(total):
                self.add("multiple_choice.sum", path, "A soma positiva deve ser 100, com tolerância de 0.0001 ponto percentual.")
        elif kind == "truefalse":
            if len(answers) != 2 or {answer.text for answer in answers} != {"true", "false"} or sorted(grades) != [Decimal(0), Decimal(100)]:
                self.add("truefalse.answers", path, "Verdadeiro/falso exige os dois rótulos padronizados e frações integral e zero.")
        elif kind in {"shortanswer", "numerical"}:
            if any(number < 0 for number in grades) or Decimal(100) not in grades:
                self.add("answers.grades", path, "Este tipo exige frações não negativas e ao menos uma fração integral.")
        return answers


def parse_bank(data: bytes, *, base_dir: Path) -> Bank:
    """Validate a complete bank, then decode its local images within bank limits."""
    from dataclasses import replace
    from .media import MAX_BANK_IMAGE_BYTES, MediaError, load_image

    raw = _decode_json(data)
    check = _Validator()
    obj = check.object(raw, "", {"schema_version", "title", "questions"})
    if type(obj.get("schema_version")) is not int or obj.get("schema_version") != 1:
        check.add("schema.version", "schema_version", "A versão do esquema deve ser o inteiro 1.")
    title = check.string(obj.get("title"), "title", minimum=1)
    questions: list[Question] = []
    images: list[dict[str, str] | None] = []
    seen_ids: set[str] = set()
    raw_questions = obj.get("questions")
    if not isinstance(raw_questions, list) or not 1 <= len(raw_questions) <= MAX_QUESTIONS:
        check.add("questions.count", "questions", "O banco deve conter de 1 a 1000 questões.")
    else:
        for index, question in enumerate(raw_questions):
            location = f"questions[{index}]"
            parsed, image = check.question(question, location)
            if parsed.id in seen_ids:
                check.add("question.duplicate_id", f"{location}.id", "O identificador deve ser único no banco.")
            seen_ids.add(parsed.id)
            questions.append(parsed)
            images.append(image)
    if check.diagnostics:
        raise ValidationError(tuple(check.diagnostics))
    total_image_bytes = 0
    for index, raw_image in enumerate(images):
        if raw_image is None:
            continue
        location = f"questions[{index}].image"
        try:
            asset = load_image(raw_image["path"], raw_image["alt"], base_dir=base_dir)
            total_image_bytes += len(asset.data)
            if total_image_bytes > MAX_BANK_IMAGE_BYTES:
                check.add("image.bank_size", location, "As imagens normalizadas excedem o limite cumulativo de 16 MiB.")
                break
            questions[index] = replace(questions[index], image=asset)
        except MediaError as exc:
            check.add(exc.code, f"{location}.path", exc.message)
    if check.diagnostics:
        raise ValidationError(tuple(check.diagnostics))
    return Bank(title, tuple(questions))


def load_bank(path: Path) -> Bank:
    """Read only the allowed JSON size; preserve I/O errors for the CLI's code 2."""
    with path.open("rb") as stream:
        data = stream.read(MAX_JSON_BYTES + 1)
    return parse_bank(data, base_dir=path.parent)


def validate_bank(data: bytes, *, base_dir: Path) -> tuple[Diagnostic, ...]:
    try:
        bank = parse_bank(data, base_dir=base_dir)
    except ValidationError as exc:
        return exc.diagnostics
    return bank_diagnostics(bank)


def _has_wildcard(pattern: str) -> bool:
    escaped = False
    for char in pattern:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "*":
            return True
    return False


def _moodle_text_warnings(question: Question, location: str) -> list[Diagnostic]:
    """Warn for direct XML strings affected by the pinned consumer's cleanup.

    Source facts: qformat_xml.getpath(istext=true) uses PHP trim(), and
    qformat_default.clean_question_name/split_category_path use PARAM_TEXT.
    HTML fragments emitted for prompts, choice answers and feedback have outer
    <p> elements, so their original spaces are not at the trimmed XML boundary.
    This is a warning heuristic, not a Python reimplementation of PHP cleanup.
    """
    result: list[Diagnostic] = []
    direct = [(f"{location}.name", question.name)]
    direct.extend((f"{location}.tags[{index}]", tag) for index, tag in enumerate(question.tags))
    direct.extend((f"{location}.category[{index}]", segment) for index, segment in enumerate(question.category))
    if question.type == "shortanswer":
        direct.extend((f"{location}.answers[{index}].text", answer.text or "") for index, answer in enumerate(question.answers))
    for path, text in direct:
        # PHP's default trim is ASCII; Unicode spaces such as NBSP are not
        # removed by this particular operation. NUL/VT are already invalid XML.
        if text != text.strip(" \t\r\n"):
            result.append(Diagnostic("moodle.trim", path, "O Moodle remove espaços ASCII externos deste campo ao importar; o compilador preserva o original.", "warning"))
    for path, text in [(f"{location}.name", question.name), *((f"{location}.category[{index}]", segment) for index, segment in enumerate(question.category))]:
        if re.search(r"<[A-Za-z0-9!/?]", text):
            # PARAM_TEXT usually strips tags, while some valid multilang tags
            # survive. It does not decode ordinary HTML entities on its own.
            result.append(Diagnostic("moodle.name_markup", path, "O Moodle pode sanitizar marcação deste nome com PARAM_TEXT ao importar; o compilador preserva o texto original.", "warning"))
    return result


def _moodle_tag_warnings(tags: tuple[str, ...], location: str) -> list[Diagnostic]:
    """Identify known PARAM_TAG changes without implementing a PHP sanitizer.

    The pinned consumer removes ASCII controls and < > `, collapses whitespace,
    and uses mb_strtolower for identity. Python lower() is a conservative
    candidate for possible collisions, not a guarantee of identical Unicode
    behavior across Python/PHP versions. In particular, do not use casefold():
    it would conflate ordinary lowercase-distinct tags such as Straße/STRASSE.
    """
    result: list[Diagnostic] = []
    identities: set[str] = set()
    removed_characters = str.maketrans("", "", "<>`" + "".join(chr(code) for code in range(32)) + "\x7f")
    for index, tag in enumerate(tags):
        path = f"{location}.tags[{index}]"
        trimmed = tag.strip(" \t\r\n")
        known_clean = re.sub(" +", " ", trimmed.translate(removed_characters)).strip(" ")
        if known_clean != trimmed:
            result.append(Diagnostic("moodle.tag_normalization", path, "O Moodle remove caracteres especiais ou controles ASCII desta tag e reduz sequências de espaços; o compilador preserva o original.", "warning"))
        # PCRE's Unicode whitespace properties and mbstring's Unicode tables
        # may differ from Python's. Warn honestly rather than claim parity.
        unicode_space = any(char.isspace() and ord(char) > 127 for char in tag)
        if unicode_space:
            result.append(Diagnostic("moodle.tag_unicode_space", path, "Esta tag contém espaço Unicode que pode ser normalizado pelo Moodle; o resultado depende das regras Unicode do consumidor.", "warning"))
        if known_clean in {"", "0"}:
            # create_if_missing applies PHP array_filter before creating tags:
            # both an empty cleaned string and the string zero are discarded.
            result.append(Diagnostic("moodle.tag_discard", path, "A limpeza e a filtragem de tags do Moodle descartam esta tag; ela continua presente no banco e nas exportações locais.", "warning"))
            continue
        # Include Unicode whitespace only as a potential-collision candidate.
        candidate = " ".join(known_clean.split()).lower()
        if candidate in identities:
            result.append(Diagnostic("moodle.tag_collision", path, "Esta tag pode compartilhar identidade com outra da mesma questão após limpeza, espaços e conversão para minúsculas no Moodle; versões Unicode e regras do banco de dados podem afetar a equivalência.", "warning"))
        identities.add(candidate)
    return result


def bank_diagnostics(bank: Bank) -> tuple[Diagnostic, ...]:
    """Warnings never include an answer, question text or local file path."""
    result: list[Diagnostic] = []
    for index, question in enumerate(bank.questions):
        location = f"questions[{index}]"
        result.extend(_moodle_text_warnings(question, location))
        if "\r" in question.name:
            result.append(Diagnostic("moodle.name_carriage_return", f"{location}.name", "O parser XML do Moodle não preserva retorno de carro neste nome; o compilador preserva o texto original.", "warning"))
        result.extend(_moodle_tag_warnings(question.tags, location))
        with localcontext() as context:
            context.prec = 64
            penalty_delta = abs(Decimal(question.penalty) - Decimal("0.3333333"))
        if Decimal(0) < penalty_delta < Decimal("0.005"):
            result.append(Diagnostic("moodle.penalty_normalization", f"{location}.penalty", "O Moodle 4.5 normaliza esta penalidade para 0.3333333 por estar a menos de 0.005 desse valor; o compilador preserva o decimal informado.", "warning"))
        if question.type == "shortanswer":
            for answer_index, answer in enumerate(question.answers):
                if _has_wildcard(answer.text or ""):
                    result.append(Diagnostic("shortanswer.wildcard", f"{location}.answers[{answer_index}].text", "O padrão contém curinga do Moodle; não é uma resposta literal.", "warning"))
        if question.type == "multiple_choice":
            total = _positive_sum([Decimal(answer.fraction) for answer in question.answers])
            if total != Decimal(100):
                result.append(Diagnostic("multiple_choice.rounding", f"{location}.answers", "A soma positiva difere de 100 dentro da tolerância de 0.0001 ponto percentual; os pesos são preservados.", "warning"))
        if question.type == "numerical":
            result.append(Diagnostic("numerical.engine", location, "O compilador preserva decimais; a correção usa o mecanismo numérico próprio do Moodle, sem garantia de aritmética decimal exata.", "warning"))
    return tuple(result)
