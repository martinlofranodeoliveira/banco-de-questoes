# Contribuir

Descreva o comportamento observado, a versão de Python/Pillow e um exemplo mínimo fictício. Preserve o formato fechado do banco e os diagnósticos sem conteúdo. Mudanças no XML precisam de teste de importação e correção pelo consumidor real, além de um parser XML independente.

```sh
python -m venv .venv
```

Ative o ambiente e execute:

```sh
python -m pip install -e . build==1.6.1
python -m unittest discover -s tests -v
python -m build
python scripts/check_release.py
```

O teste Moodle está documentado em `docs/INTEROPERABILIDADE.md`. Use Docker local, containers descartáveis próprios e os dados sintéticos do exemplo. Não use um curso de produção nem credenciais reais.

Inclua testes que demonstrem o requisito: pesos, padrões, tolerância, caracteres especiais, anexos, exportações, concorrência ou preservação de saídas conforme a mudança. Não adicione testes que apenas repitam a implementação. Não edite exemplos esperados para ocultar uma divergência do consumidor.

O banco do exemplo em `examples/` e a cópia distribuída em `src/banco_questoes/sample/` precisam permanecer byte a byte iguais. `scripts/check_release.py` confere esse vínculo e o conteúdo das distribuições. Não versione ambientes, caches, bancos de dados do Moodle, imagens Docker, fontes externas baixadas ou arquivos com gabaritos reais.

As contribuições devem permitir distribuição sob MIT. Dependências e referências têm avisos próprios; não copie código GPL do Moodle para os módulos do compilador MIT.
