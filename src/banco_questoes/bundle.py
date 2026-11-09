"""Pacote autocontido; nada é publicado na rede por este módulo."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from PIL import __version__ as pillow_version

from . import __version__
from .models import Bank
from .export import moodle_xml, review_html, report_dict, report_markdown

MAX_BUNDLE_BYTES = 96 * 1024 * 1024


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def bundle_bytes(bank: Bank) -> bytes:
    """Gere o ZIP inteiro antes de qualquer publicação local."""
    files = {
        "questions.xml": moodle_xml(bank),
        "teacher.html": review_html(bank, include_answers=True).encode("utf-8"),
        "student.html": review_html(bank, include_answers=False).encode("utf-8"),
        "report.json": json_bytes(report_dict(bank)),
        "report.md": report_markdown(bank).encode("utf-8"),
        "LEIA-ME.txt": (
            "BANCO DE QUESTÕES · PACOTE LOCAL\n\n"
            "questions.xml e teacher.html CONTÊM GABARITOS. Revise antes de compartilhar.\n"
            "student.html é um caderno de leitura, não uma prova interativa.\n"
            "Não há correção pelo navegador, PDF próprio ou conexão com LMS neste pacote.\n\n"
            "1. Extraia este ZIP e confira report.md e teacher.html.\n"
            "2. No banco de questões do seu curso Moodle, escolha Importar > Moodle XML.\n"
            "3. Ative a leitura de categorias do arquivo e selecione questions.xml.\n"
            "4. Revise categoria, notas, padrões de resposta e imagens no Moodle.\n"
            "Uma reimportação não é uma sincronização idempotente. Use um curso de teste primeiro.\n\n"
            "manifest.json lista SHA256 e tamanho dos demais arquivos.\n"
            "A aplicação não confere a qualidade pedagógica nem a veracidade dos enunciados.\n"
            "Código e documentação: MIT. Fontes de terceiros: THIRD_PARTY_NOTICES.md no repositório.\n"
            "https://github.com/martinlofranodeoliveira/banco-de-questoes\n"
        ).encode("utf-8"),
    }
    manifest = {
        "schema_version": 1,
        "generator": {"name": "lofrano-banco-questoes", "version": __version__, "pillow": pillow_version},
        "files": [{"path": name, "bytes": len(data), "sha256": sha256(data).hexdigest()} for name, data in sorted(files.items())],
    }
    files["manifest.json"] = json_bytes(manifest)
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100600 << 16
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    result = output.getvalue()
    if len(result) > MAX_BUNDLE_BYTES:
        raise ValueError("O pacote excedeu o limite de 96 MiB.")
    return result
