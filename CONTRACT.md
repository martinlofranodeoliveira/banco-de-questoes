# Contrato de implementação · Banco de Questões

Ferramenta Python 3.11+, CLI/biblioteca, licença MIT, documentação em português. Compila bancos JSON explícitos para Moodle XML e cadernos HTML locais; não é um LMS, corretor próprio, QTI ou importador de bancos existentes. O aceite inclui importação e correção pelo Moodle 4.5 em ambiente descartável com versão fixada. Sem uso de conta, serviço ou dados reais.

## Entrada JSON v1

Objeto fechado `{schema_version: 1, title: string, questions: [...]}`. Máximo 2 MiB UTF-8, 1000 questões, 20 alternativas/respostas por questão. Campos desconhecidos e chaves JSON repetidas são erros; nenhum valor inválido é silenciosamente corrigido. Strings XML 1.0 válidas, sem controles (exceto TAB/LF/CR), sem substitutos Unicode nem U+FFFE/U+FFFF. Texto não é HTML.

Questão: campos obrigatórios `id`, `type`, `category`, `name`, `text`, `answers`; opcionais `points` ("1"), `penalty` ("0.3333333"), `tags` ([]), `feedback` (""), `image` (null), `case_sensitive` (false; somente shortanswer), `shuffle` (true; somente escolhas).

- `id`: ASCII `[A-Za-z][A-Za-z0-9._-]{0,99}`, único no banco; exportado como idnumber do Moodle. Isso não promete importação idempotente em um LMS existente.
- `type`: `single_choice`, `multiple_choice`, `truefalse`, `shortanswer`, `numerical`.
- `category`: 1–8 segmentos, cada um 1–100 caracteres, sem `/`, CR/LF/TAB e sem segmentos vazios, `.` ou `..`; caminho abaixo de `$course$` no XML. Segmento literal `top` após trim ASCII é recusado porque é marcador reservado do consumidor; `Top` é distinto.
- `name`: 1–200 caracteres; `text`: 1–10000; `feedback`: até 10000; no máximo 20 tags únicas de 1–100 caracteres. Espaço externo não é removido silenciosamente; rejeitar campos obrigatórios compostos só por espaços.
- `points`: decimal positivo até 1000, com no máximo 7 casas; `penalty`: decimal de 0 a 1, até 7 casas. Números decimais são strings em notação comum com ponto; sem exponentes, NaN, infinito ou vírgula.
- Resposta: `{text: string, fraction: string, feedback?: string}` nos quatro primeiros tipos. Fração é percentual explícito, dentre as frações aceitas por `fraction_options_full()` do Moodle 4.5; o modelo expõe a tabela usada e a precisão/tolerância, sem inferir notas.
- `single_choice`: 2–20 alternativas, exatamente uma fração 100; demais zero ou negativas válidas.
- `multiple_choice`: 2–20 alternativas, pelo menos uma positiva e uma negativa; soma positiva 100 com tolerância de 0.0001 ponto percentual, explicitada no relatório. Não redistribuir pesos.
- `truefalse`: exatamente duas respostas `text: "true"` e `text: "false"`, uma fração 100 e outra 0; a apresentação HTML traduz esses rótulos para português.
- `shortanswer`: 1–20 respostas, frações não negativas, ao menos uma 100. `text` contém o padrão de resposta do Moodle: `*` e escapes são mantidos; avisar sobre padrões com curingas, sem dizer que são respostas literais. `case_sensitive` explícito. CR (`\r`) é recusado, inclusive em CRLF: o parser real do consumidor o descarta; LF e TAB internos continuam permitidos. Não substituir ou normalizar padrões silenciosamente.
- `numerical`: respostas `{value: string, tolerance: string, fraction: string, feedback?: string}`. Valores decimais finitos com até 15 algarismos significativos e 7 casas; tolerância de 0 a 1e9; frações não negativas e ao menos uma 100. Sem unidades. Não alegar correção decimal exata dentro do Moodle, que usa seu próprio mecanismo numérico.
- `image`: `{path: string, alt: string}`; caminho relativo explícito ao diretório do banco (sem absolutos, `..`, barras invertidas ou links simbólicos), PNG/JPEG até 8 MiB/16 MP. Pillow decodifica integralmente, aplica orientação EXIF e normaliza para PNG até 1600 px, sem ampliação, removendo metadados; não prometer preservação colorimétrica entre perfis. Máximo 2 MiB por PNG e 16 MiB no banco. Arquivo XML usa nome estável pelo SHA256 normalizado, sem caminho absoluto. `alt`: 1–500 caracteres.

## API compartilhada

`models.py` expõe dataclasses imutáveis `Answer(text: str|None, value: str|None, tolerance: str|None, fraction: str, feedback: str)`, `ImageAsset(filename: str, alt: str, data: bytes, width: int, height: int, sha256: str)`, `Question(id, type, category: tuple[str,...], name, text, points, penalty, tags: tuple[str,...], feedback, answers: tuple[Answer,...], image: ImageAsset|None, case_sensitive: bool, shuffle: bool)`, `Bank(title, questions: tuple[Question,...])` e `Diagnostic(code, path, message, severity='error')`.

`ValidationError` contém `.diagnostics: tuple[Diagnostic,...]`. Diagnósticos não ecoam o texto, gabarito, conteúdo de arquivo ou caminho absoluto. Caminho lógico ex. `questions[2].answers[0].fraction`.

Avisos identificam curingas, soma percentual aproximada e normalizações conhecidas do Moodle para espaços ASCII externos, CR em nomes, marcação em nomes/categorias, tags e penalidades próximas de um terço. Tags podem sofrer limpeza, descarte e união de identidades; avisos de colisão são conservadores e não prometem reproduzir todas as regras Unicode/colação do consumidor. O compilador não faz essas normalizações. Texto de resposta pode ter até 10000 caracteres. APNG é recusado, para não descartar quadros silenciosamente. Controles DEL/C1 também são recusados. CR em nós de texto XML é emitido como referência `&#13;`, para que um parser XML padrão o preserve; isso não corrige o descarte pelo parser específico do Moodle. O validador recusa CR em padrões de resposta curta por esse motivo.

`parse_bank(data: bytes, *, base_dir: pathlib.Path) -> Bank` valida/normaliza; `load_bank(path: pathlib.Path) -> Bank` lê com limite; `validate_bank(data, *, base_dir) -> tuple[Diagnostic,...]` devolve diagnósticos sem lançar para entrada inválida. `bank_diagnostics(bank) -> tuple[Diagnostic,...]` devolve avisos (curingas, arredondamento de soma, etc.). Todo dado aceito fica disponível para as exportações.

`export.py` expõe `moodle_xml(bank: Bank) -> bytes` (UTF-8, declaração primeira linha, sem BOM); `review_html(bank: Bank, *, include_answers: bool) -> str`; `report_dict(bank: Bank) -> dict`; `report_markdown(bank: Bank) -> str`. Arquivos são determinísticos para o mesmo Bank. Exportação depende do modelo, nunca importa o CLI.

XML: categoria antes de cada mudança de caminho, idnumber, nome, HTML escapado a partir de texto simples, imagem incorporada em questiontext/file base64 usando `@@PLUGINFILE@@/nome.png`, notas, penalidades, tags e feedback. Escolhas: multichoice, single true/false, shuffleanswers, answernumbering abc e feedbacks combinados vazios explícitos. Resposta curta: usecase. Numérica: tolerance, sem unidades. O teste real do Moodle pode exigir ajuste de detalhes semânticos antes do congelamento.

HTML é documento de revisão, sem JS, formulários ou rede; CSP restritiva, imagens PNG data URI, texto escapado, CSS de leitura/impressão. Caderno docente identifica visivelmente que contém gabarito; caderno do aluno omite frações, respostas curtas/numéricas corretas e feedback, mas preserva alternativas de escolha/verdadeiro-falso e enunciados. Não é uma avaliação interativa nem PDF próprio.

## CLI e distribuição

Root implementa `banco-questoes validate BANCO [--format json|markdown] [--output ARQUIVO]`, `compile BANCO --output PACOTE.zip`, `preview BANCO --output ARQUIVO.html [--student]`, `init --directory PASTA-NOVA`. Compile inclui `questions.xml`, `teacher.html`, `student.html`, `report.json`, `report.md`, `manifest.json` e `LEIA-ME.txt`. Manifesto contém hashes/tamanhos de todos os outros arquivos, sem relógio ou caminhos privados. ZIP usa ordem/atributos/data fixos; nenhum destino existente é sobrescrito. CLI mostra somente resumo/diagnósticos, não gabarito no console. Saída inválida não é publicada. Códigos 0 sucesso, 1 banco inválido, 2 uso/I/O/publicação. Exportações docentes e XML contêm gabaritos por finalidade; isso é explicitado nos nomes/avisos.

Runtime Pillow com versão declarada/testada; sem outras dependências obrigatórias. Testes de domínio e CLI com dados sintéticos, consumidor real Moodle separado e reproduzível. CI Python 3.11–3.14 e integração Moodle fixada; build wheel/sdist, instalação fora do checkout e verificação dos assets distribuídos. Sem publicação no PyPI, sem alterações no README principal do perfil.
