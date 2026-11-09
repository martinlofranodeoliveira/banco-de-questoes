#!/usr/bin/env python3
"""Importa e corrige um banco sintético no Moodle fixado, sem publicar portas."""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = json.loads((Path(__file__).with_name("versions.json")).read_text())


def run(args: list[str], *, log: Path | None = None, timeout: int = 600) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if log:
        log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"comando {args[0]} falhou ({result.returncode}); consulte o log local")
    return result.stdout.strip()


def prepare_input(bank_path: Path, destination: Path, cases_path: Path | None) -> None:
    from banco_questoes.models import MOODLE_FRACTIONS, ValidationError, load_bank, parse_bank
    from banco_questoes.export import moodle_xml

    bank = load_bank(bank_path)
    (destination / "questions.xml").write_bytes(moodle_xml(bank))
    expected = []
    for question in bank.questions:
        item = {
            "id": question.id, "type": question.type,
            "category": list(question.category), "name": question.name,
            "text": question.text, "points": question.points,
            "penalty": question.penalty, "tags": list(question.tags),
            "feedback": question.feedback, "case_sensitive": question.case_sensitive,
            "shuffle": question.shuffle,
            "answers": [
                {"text": a.text, "value": a.value, "tolerance": a.tolerance,
                 "fraction": a.fraction, "feedback": a.feedback}
                for a in question.answers
            ],
            "image": None,
        }
        if question.image:
            image = question.image
            item["image"] = {"filename": image.filename, "alt": image.alt,
                             "sha256": image.sha256, "size": len(image.data)}
        expected.append(item)
    (destination / "expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=2))
    (destination / "fractions.json").write_text(json.dumps(MOODLE_FRACTIONS))
    cases = json.loads(cases_path.read_text()) if cases_path else {}
    (destination / "cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2))
    control_input = {
        "schema_version": 1,
        "title": "Probe sintético de controles",
        "questions": [{
            "id": "control-short", "type": "shortanswer", "category": ["Probe de controles"],
            "name": "Controle interno", "text": "Probe sintético de padrão do consumidor.",
            "answers": [{"text": "ABCD", "fraction": "100"}], "case_sensitive": True,
        }],
    }
    baseline = parse_bank(json.dumps(control_input).encode("utf-8"), base_dir=destination)
    control_probes = {}
    patterns = {"CR": "AB\rCD", "LF": "AB\nCD", "TAB": "AB\tCD", "CRLF": "AB\r\nCD"}
    observed_parser_hex = {"CR": "41424344", "LF": "41420a4344", "TAB": "4142094344", "CRLF": "41420a4344"}
    for label, pattern in patterns.items():
        should_reject = "\r" in pattern
        control_input["questions"][0]["answers"][0]["text"] = pattern
        diagnostics = []
        try:
            candidate = parse_bank(json.dumps(control_input).encode("utf-8"), base_dir=destination)
        except ValidationError as error:
            if not should_reject or not error.diagnostics or any(
                item.path != "questions[0].answers[0].text" or item.code != "shortanswer.carriage_return"
                for item in error.diagnostics
            ):
                raise RuntimeError("diagnóstico inesperado no probe de controles") from None
            diagnostics = [item.code for item in error.diagnostics]
            # Deliberately bypass the validator only for a legacy counterexample.
            # This XML demonstrates why CR is refused; it is never imported as
            # an accepted question or claimed to preserve the Moodle pattern.
            question = replace(baseline.questions[0], answers=(replace(baseline.questions[0].answers[0], text=pattern),))
            candidate = replace(baseline, questions=(question,))
        else:
            if should_reject:
                raise RuntimeError("o validador precisa recusar CR em padrão shortanswer")
        compiled = moodle_xml(candidate)
        standard_decoded = ET.fromstring(compiled).find('./question[@type="shortanswer"]/answer/text').text
        if standard_decoded != pattern:
            raise RuntimeError("a serialização XML alterou o probe de controles")
        (destination / f"legacy-{label}.xml").write_bytes(compiled)
        control_probes[label] = {
            "source_hex": pattern.encode("utf-8").hex(),
            "standard_xml_decoded_hex": standard_decoded.encode("utf-8").hex(),
            "expected_moodle_parser_hex": observed_parser_hex[label],
            "validation": "rejected" if should_reject else "accepted",
            "diagnostics": diagnostics,
            "xml_from_unvalidated_legacy_bank": should_reject,
        }
    (destination / "control-probes.json").write_text(json.dumps(control_probes, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank", type=Path, required=True, help="banco exclusivamente sintético")
    parser.add_argument("--cases", type=Path, help="casos explícitos de resposta curta e numérica")
    parser.add_argument("--output", type=Path, default=ROOT / "local/moodle-integration/latest")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("o diretório de saída precisa estar vazio ou ainda não existir")
    output.mkdir(parents=True, exist_ok=True)
    prepare_input(args.bank.resolve(), output, args.cases)

    cache = ROOT / "local/moodle-integration"
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / "moodle.tar.gz"
    if not archive.exists():
        url = f"https://codeload.github.com/moodle/moodle/tar.gz/{VERSIONS['moodle_commit']}"
        partial = archive.with_suffix(".download")
        with urllib.request.urlopen(url, timeout=120) as source, partial.open("wb") as target:
            shutil.copyfileobj(source, target)
        if hashlib.sha256(partial.read_bytes()).hexdigest() != VERSIONS["moodle_archive_sha256"]:
            raise RuntimeError("SHA256 da fonte Moodle não confere")
        partial.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != VERSIONS["moodle_archive_sha256"]:
        raise RuntimeError("SHA256 da fonte Moodle não confere")
    for image in (VERSIONS["php_image"], VERSIONS["postgres_image"]):
        if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
            run(["docker", "pull", image], log=output / "pull.log", timeout=600)

    token = "banco-questoes-" + uuid.uuid4().hex[:12]
    network, database = token + "-net", token + "-db"
    label = ["--label", "banco-questoes.integration=true", "--label", f"banco-questoes.run={token}"]
    containers: list[str] = []
    made_network = False
    # Dados e credenciais são deliberadamente fictícios e descartáveis.
    with tempfile.TemporaryDirectory(prefix=token + "-", dir=cache) as temporary:
        temporary_path = Path(temporary)
        with tarfile.open(archive, "r:gz") as source:
            # O arquivo só é extraído após conferir o hash fixado. data_filter
            # também existe no Python 3.11 atualizado, mas não no 3.11 inicial.
            options = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
            source.extractall(temporary_path, **options)
        source_dir = temporary_path / ("moodle-" + VERSIONS["moodle_commit"])
        data_dir = temporary_path / "moodledata"
        data_dir.mkdir()
        try:
            run(["docker", "network", "create", "--internal", *label, network])
            made_network = True
            containers.append(database)
            run(["docker", "run", "-d", "--name", database, *label,
                 "--network", network, "--network-alias", "moodle-db",
                 "--memory", "512m", "--memory-swap", "512m", "--cpus", "0.75",
                 "--pids-limit", "128", "--tmpfs", "/var/lib/postgresql/data:rw,size=384m",
                 "-e", "POSTGRES_DB=questionstest", "-e", "POSTGRES_USER=questionstest",
                 "-e", "POSTGRES_PASSWORD=synthetic-integration-only",
                 VERSIONS["postgres_image"]])
            for attempt in range(60):
                ready = subprocess.run(["docker", "exec", database, "pg_isready", "-U", "questionstest"],
                                       capture_output=True)
                if ready.returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("PostgreSQL descartável não ficou pronto")

            def php(name: str, command: list[str], log: str) -> None:
                container = token + "-" + name
                containers.append(container)
                run(["docker", "run", "--rm", "--name", container, *label,
                     "--network", network, "--memory", "1536m", "--memory-swap", "1536m",
                     "--cpus", "1.25", "--pids-limit", "128",
                     "--user", f"{os.getuid()}:{os.getgid()}",
                     "--mount", f"type=bind,src={source_dir},dst=/var/www/html",
                     "--mount", f"type=bind,src={data_dir},dst=/var/moodledata",
                     "--mount", f"type=bind,src={ROOT / 'scripts/integration'},dst=/harness,readonly",
                     "--mount", f"type=bind,src={output},dst=/results",
                     "--workdir", "/var/www/html", "--entrypoint", "php",
                     VERSIONS["php_image"], "-d", "max_input_vars=5000", *command],
                    log=output / log, timeout=600)

            php("install", ["admin/cli/install.php", "--non-interactive", "--agree-license",
                 "--lang=en", "--wwwroot=http://moodle.invalid", "--dataroot=/var/moodledata",
                 "--dbtype=pgsql", "--dbhost=moodle-db", "--dbname=questionstest",
                 "--dbuser=questionstest", "--dbpass=synthetic-integration-only",
                 "--fullname=Synthetic integration", "--shortname=synthetic",
                 "--adminuser=synthetic-admin", "--adminpass=Synthetic-test-only!45",
                 "--adminemail=synthetic@example.invalid", "--supportemail=synthetic@example.invalid"],
                "install.log")
            php("verify", ["/harness/verify.php"], "verify.log")
            evidence = json.loads((output / "evidence.json").read_text())
            evidence["versions"] = VERSIONS
            evidence["questions_xml_sha256"] = hashlib.sha256((output / "questions.xml").read_bytes()).hexdigest()
            evidence["resource_policy"] = {"ports_published": False, "network_internal": True,
                                            "max_memory_mib_total": 2048, "max_cpus_total": 2}
            (output / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        finally:
            for container in reversed(containers):
                subprocess.run(["docker", "rm", "-fv", container], capture_output=True)
            if made_network:
                subprocess.run(["docker", "network", "rm", network], capture_output=True)
            remaining_containers = run(["docker", "ps", "-aq", "--filter", f"label=banco-questoes.run={token}"])
            remaining_networks = run(["docker", "network", "ls", "-q", "--filter", f"label=banco-questoes.run={token}"])
            if remaining_containers or remaining_networks:
                raise RuntimeError("limpeza incompleta dos recursos desta execução")
        evidence["cleanup_verified"] = True
        (output / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        print(f"Moodle real: {evidence['question_count']} questões; {evidence['grading_case_count']} correções; round-trip OK; recursos removidos.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"Integração Moodle falhou: {error}", file=sys.stderr)
        raise SystemExit(1)
