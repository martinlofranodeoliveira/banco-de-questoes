"""Interface de linha de comando em português."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from . import __version__
from .bundle import bundle_bytes, json_bytes
from .export import report_dict, report_markdown, review_html
from .files import create_sample, write_new
from .models import ValidationError, load_bank


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="banco-questoes", description="Valide questões locais e compile Moodle XML com cadernos de revisão.")
    result.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = result.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="Validar e relatar sem mostrar gabaritos.")
    validate.add_argument("bank", type=Path, metavar="BANCO")
    validate.add_argument("--format", choices=("json", "markdown"), default="json")
    validate.add_argument("--output", type=Path, metavar="ARQUIVO")
    compile_command = commands.add_parser("compile", help="Gerar ZIP com XML, cadernos, relatório e manifesto.")
    compile_command.add_argument("bank", type=Path, metavar="BANCO")
    compile_command.add_argument("--output", required=True, type=Path, metavar="PACOTE.zip")
    preview = commands.add_parser("preview", help="Gerar caderno HTML; padrão docente contém gabarito.")
    preview.add_argument("bank", type=Path, metavar="BANCO")
    preview.add_argument("--output", required=True, type=Path, metavar="ARQUIVO.html")
    preview.add_argument("--student", action="store_true", help="Omitir o gabarito e feedback no caderno do aluno.")
    init = commands.add_parser("init", help="Criar banco fictício e imagem original numa pasta nova.")
    init.add_argument("--directory", required=True, type=Path, metavar="PASTA-NOVA")
    return result


def _diagnostics(error: ValidationError) -> dict:
    return {"valid": False, "diagnostics": [asdict(item) for item in error.diagnostics]}


def _invalid_markdown(data: dict) -> bytes:
    lines = ["# Banco inválido", ""]
    for item in data["diagnostics"]:
        lines.append(f"- `{item['code']}` · `{item['path']}`: {item['message']}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "init":
            create_sample(args.directory)
            print(json.dumps({"created": True, "files": 2, "example": "fictitious"}))
            return 0
        try:
            bank = load_bank(args.bank)
        except ValidationError as error:
            data = _diagnostics(error)
            if args.command == "validate":
                payload = _invalid_markdown(data) if args.format == "markdown" else json_bytes(data)
                if args.output:
                    write_new(args.output, payload)
                else:
                    sys.stdout.write(payload.decode("utf-8"))
            else:
                sys.stderr.write(json_bytes(data).decode("utf-8"))
            return 1
        if args.command == "validate":
            payload = report_markdown(bank).encode("utf-8") if args.format == "markdown" else json_bytes({"valid": True, **report_dict(bank)})
            if args.output:
                write_new(args.output, payload)
            else:
                sys.stdout.write(payload.decode("utf-8"))
            return 0
        if args.command == "compile":
            payload = bundle_bytes(bank)
        else:
            payload = review_html(bank, include_answers=not args.student).encode("utf-8")
        write_new(args.output, payload)
        print(json.dumps({"written": True, "bytes": len(payload), "questions": len(bank.questions), "contains_answers": args.command == "compile" or not args.student}))
        return 0
    except FileExistsError:
        message = {"error": "OUTPUT_EXISTS", "message": "O destino já existe e foi preservado. Escolha outro nome."}
    except (OSError, ValueError):
        message = {"error": "IO_OR_OUTPUT", "message": "Não foi possível ler ou publicar os arquivos. Confira limites, permissões, diretório e suporte a hard links."}
    sys.stderr.write(json.dumps(message, ensure_ascii=False) + "\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
