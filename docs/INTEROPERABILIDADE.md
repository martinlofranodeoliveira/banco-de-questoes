# Interoperabilidade verificada

O teste usa o **Moodle real**, sem substituir seu importador ou corretor por implementações do compilador. A evidência aceita está em [tests/integration/evidence.json](../tests/integration/evidence.json); o procedimento reproduzível está em [scripts/integration/README.md](../scripts/integration/README.md).

## Consumidor fixado

| Componente | Versão exercitada |
| --- | --- |
| Moodle | 4.5.15+ (Build: 20261030), commit `c0690bbc765fccacd4956452cbff3f6aacad77c5` |
| PHP | 8.3.36, imagem oficial Moodle HQ fixada por digest |
| PostgreSQL | 17.10, imagem oficial fixada por digest |
| Pillow do compilador | 13.0.0 |

A fonte Moodle é baixada separadamente e conferida por SHA256. [versions.json](../scripts/integration/versions.json) fixa a fonte e as imagens. O harness é código original deste projeto que chama o Moodle instalado; o código GPL do Moodle não é copiado para o pacote MIT.

## O que foi exercitado

- Oito questões do exemplo, representando os cinco modelos JSON: escolha simples, escolha múltipla, verdadeiro/falso, resposta curta e numérica.
- Importação por `qformat_xml::importprocess()` com frações inválidas recusadas; consulta ao banco e carregamento por `question_bank::load_question()`.
- Comparação de IDs, nomes, categorias, texto, notas, penalidades, tags, alternativas/padrões, frações, feedbacks, tolerâncias, caixa e embaralhamento.
- Conferência de referência, nome, MIME, texto alternativo e bytes do PNG incorporado.
- **30 respostas corrigidas** por `grade_response()` e por tentativas reais do `question_engine`, persistidas no PostgreSQL e recarregadas antes da comparação.
- Respostas corretas, incorretas e parciais; curingas e caixa; valores numéricos no limite e fora da tolerância; alternativas negativas e seleção de todas as alternativas.
- Exportação pelo Moodle e reimportação num segundo curso, com igualdade dos snapshots semânticos persistidos, incluindo a imagem.
- Comparação dos 41 percentuais do compilador com `question_bank::fraction_options_full()` do consumidor.

Notas produzidas pelo Moodle são comparadas com tolerância absoluta de `0.000001` na escala 0–1. A tolerância não muda as respostas importadas nem permite divergências textuais; reflete a representação numérica do consumidor. Os percentuais próximos de um terço permanecem os informados, sem redistribuição pelo compilador.

## Normalizações do consumidor

Um probe separado confirmou que o Moodle remove espaços externos de nomes e padrões de resposta curta e normaliza uma penalidade de `0.334` para `0.3333333`. A resposta já normalizada também foi corrigida pelo seu mecanismo. Esse probe não relaxa as comparações da fixture principal.

O compilador mantém os dados fornecidos no XML e avisa quando identifica espaços ASCII externos em nomes, tags, categorias ou padrões de resposta curta, marcação potencialmente sanitizada em nomes/categorias e penalidades na faixa de normalização. A fonte do Moodle também aplica limpeza de nomes e segmentos de categoria. `top` é um segmento reservado do consumidor e é recusado, incluindo sua variante com espaços externos; `Top` não é o mesmo nome.

Tags também passam por limpeza e união de identidades no consumidor. O compilador avisa sobre caracteres/espaços sujeitos a normalização, valores potencialmente descartáveis e colisões potenciais; não altera as tags nem promete reproduzir toda a colação Unicode/DB do Moodle.

Um contraexemplo encontrado durante a validação motivou uma restrição explícita: o XML padrão preservava CR como `&#13;`, mas o parser real do Moodle descartava esse fragmento. No probe `AB\rCD`, o resultado era `ABCD`; CRLF virava LF. LF e TAB internos foram preservados nos respectivos probes. Portanto `parse_bank` recusa CR/CRLF em padrões de resposta curta com `shortanswer.carriage_return`, mantendo LF/TAB aceitos. Não se alega importação fiel de padrões com CR. A serialização XML continua usando referências para CR em outros nós, e nomes com esse caractere recebem aviso da limitação do consumidor.

Os enunciados e feedbacks são HTML produzido a partir de texto escapado e encapsulado; não são HTML arbitrário do autor. Isso não significa que toda operação de importação, edição e exportação de qualquer versão do Moodle conserve bytes idênticos.

## Escopo e limites

O teste comprova os casos e campos descritos na revisão fixada. Não é uma certificação Moodle, garantia para todos os bancos possíveis, plugins, versões, comportamentos de tentativas ou regras de avaliação pedagógica. O programa não administra questionários nem sincroniza questões existentes. Importações repetidas devem ser revisadas pelo responsável no LMS.

O runner usa somente dados fictícios numa rede Docker interna, sem portas publicadas. Limita os containers a um total de 2 GiB e 2 CPUs e remove os recursos próprios em `finally`; a execução aceita confirmou a remoção. Logs, fonte externa e snapshots detalhados ficam somente em `local/`, ignorado pelo Git. A evidência pública contém contagens, notas, versões e resultados, sem respostas fornecidas, credenciais ou caminhos privados.
