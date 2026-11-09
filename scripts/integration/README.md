# Integração com o Moodle real

Execute a partir da raiz, com Python 3.11+, pacote e dependências instalados e Docker disponível:

```sh
python -m pip install -e .
python scripts/integration/run_moodle.py \
  --bank examples/banco.json \
  --cases tests/integration/cases.json \
  --output local/moodle-integration/resultado
```

O destino precisa estar vazio. Não use bancos pessoais: as saídas locais incluem o XML docente e os snapshots das respostas. O teste usa somente os dados fictícios do exemplo. As credenciais embutidas são sintéticas, exclusivas do banco descartável; não há leitura de contas, cookies ou serviços existentes.

O runner baixa a [fonte oficial Moodle](https://github.com/moodle/moodle/commit/c0690bbc765fccacd4956452cbff3f6aacad77c5), verifica seu SHA256 e instala Moodle 4.5.15+ sobre PostgreSQL 17 e a [imagem PHP oficial do projeto Moodle](https://github.com/moodlehq/moodle-php-apache). Os dois digests OCI e a revisão da fonte estão em `versions.json`. A fonte e os logs ficam no diretório ignorado `local/`; nenhum código Moodle é distribuído neste projeto MIT. Moodle conserva sua própria licença GPL.

Cada execução cria uma rede Docker interna e recursos com prefixo e labels `banco-questoes`. Não publica portas. O limite combinado é 2 GiB e 2 CPUs; PostgreSQL usa armazenamento em memória. Os containers e a rede são removidos em `finally`, inclusive quando uma asserção ou comando falha. Uma interrupção forçada do processo pelo sistema operacional exige remover apenas os recursos com a label `banco-questoes.integration=true` da execução afetada.

`verify.php` é um harness original que usa as APIs do Moodle instalado:

1. Cria um curso descartável e importa o XML por `qformat_xml::importprocess()` com erro de fração proibido (`matchgrades=error`).
2. Consulta os registros persistidos e carrega definições reais por `question_bank::load_question()`. Compara identificadores, tipos, categorias, textos, notas, frações, feedbacks, tags, opções e anexos com o `Bank` validado da biblioteca.
3. Chama `grade_response()` e processa cada resposta numa tentativa real de `question_engine` com comportamento `deferredfeedback`. Salva a tentativa no PostgreSQL e a recarrega antes de comparar a nota. Escolhas são derivadas do banco; resposta curta e numérica usam os casos explícitos em `tests/integration/cases.json`.
4. Exporta pelo `qformat_xml::exportprocess()`, importa o resultado num segundo curso e exige igualdade dos snapshots semânticos persistidos, incluindo os bytes da imagem.

A tabela completa de 41 frações do modelo também é comparada com `question_bank::fraction_options_full()` do Moodle instalado. Um probe sintético independente confirma que o consumidor remove espaços externos de nomes/respostas curtas e normaliza penalidades próximas de um terço. Essas observações não relaxam as comparações do banco principal e não são transformações feitas pelo compilador.

Esse probe também importa as tags fictícias `<>`, `A  B`, `A B`, `Tag` e `tag` e confere o descarte da tag limpa vazia e as colisões por espaços e caixa nos registros reais.

Um contrato negativo independente exige que `parse_bank` recuse CR, inclusive CRLF, em padrões de resposta curta, com diagnóstico no campo da resposta. LF e TAB internos permanecem aceitos. Probes legados, explicitamente montados sem validação apenas para CR/CRLF e serializados por `moodle_xml`, são entregues ao `core_xml_parser` oficial do Moodle: `AB\rCD` vira `ABCD`, `AB\r\nCD` vira `AB\nCD`, enquanto LF e TAB são preservados nesses probes. Um parser XML padrão confere separadamente os bytes de origem. O contraexemplo do consumidor motivou a recusa; não se alega importação interoperável dos padrões recusados. O banco principal continua com as mesmas comparações estritas.

O comparador de floats usa tolerância absoluta de 0.000001 na escala de nota 0–1 para acomodar a tabela e o armazenamento do próprio Moodle. O resultado numérico é o produzido pelo Moodle, sem promessa de aritmética decimal exata. Os casos incluem limites de tolerância numérica, notas parciais, distinção de maiúsculas, curingas, alternativas negativas e seleção de todas as alternativas.

`evidence.json` registra os resultados e as versões sem textos ou respostas do banco principal, credenciais, caminhos absolutos ou identificadores Docker. Os probes independentes incluem apenas tags fictícias e hexadecimais dos padrões sintéticos de controle. `snapshots.json`, `moodle-reexport.xml` e logs locais permitem investigar uma falha com os dados fictícios. O resumo sanitizado da execução aceita também está em `tests/integration/evidence.json`.
