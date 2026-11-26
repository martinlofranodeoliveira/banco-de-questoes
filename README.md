# Banco de Questões

Mantenha questões em arquivos versionáveis, valide o banco e gere um **Moodle XML com imagens e gabaritos**, acompanhado por cadernos de revisão e um manifesto de hashes. Ferramenta local da [LOFRANO TECNOLOGIA](https://lofranotecnologia.com.br), em Python, com documentação em português e licença MIT.

[Conheça o projeto do banco de questões para Moodle na LOFRANO Tecnologia](https://lofranotecnologia.com.br/projetos/banco-de-questoes/)

O compilador representa múltipla escolha simples e múltipla, verdadeiro/falso, resposta curta e resposta numérica. Não cria enunciados, não avalia sua qualidade pedagógica e não administra cursos. Moodle XML é um formato específico do Moodle; não é QTI.

## Começar

Requisitos: Python 3.11 ou superior e pip. A instalação busca Pillow 13.0.0; a execução não acessa a rede.

```sh
git clone https://github.com/martinlofranodeoliveira/banco-de-questoes.git
cd banco-de-questoes
python -m venv .venv
```

Ative o ambiente com `source .venv/bin/activate` no Linux/macOS ou `.venv\Scripts\Activate.ps1` no PowerShell. Depois:

```sh
python -m pip install .
banco-questoes init --directory meu-banco
banco-questoes validate meu-banco/banco.json --format markdown
banco-questoes compile meu-banco/banco.json --output meu-banco.zip
```

`init` cria um banco **fictício** de oito questões e uma imagem original de triângulo. Edite o JSON antes de produzir conteúdo próprio. A pasta de exemplo e os destinos das exportações precisam ser novos; nenhum comando substitui arquivos existentes.

## O que vem no pacote

Extraia o ZIP gerado:

| Arquivo | Finalidade |
| --- | --- |
| `questions.xml` | Importação Moodle XML, com imagens normalizadas incorporadas e gabaritos |
| `teacher.html` | Revisão docente, com notas, respostas, feedback e gabaritos visíveis |
| `student.html` | Caderno de leitura, sem a seção de respostas corretas e feedback |
| `report.json`, `report.md` | Contagens e avisos, sem repetir enunciados ou respostas |
| `manifest.json` | SHA256 e tamanho dos seis outros arquivos |
| `LEIA-ME.txt` | Orientação de uso e identificação dos arquivos com gabarito |

**XML e caderno docente contêm gabaritos por finalidade.** O caderno do aluno preserva os enunciados e as alternativas: não tenta apagar uma resposta que o próprio autor tenha escrito dentro do enunciado. Revise todo arquivo antes de distribuí-lo. HTML é um documento estático, sem formulários, correção interativa, scripts ou recursos de rede. A impressão/PDF depende das opções do navegador; não há gerador próprio de PDF.

Também é possível gerar somente um caderno:

```sh
banco-questoes preview meu-banco/banco.json --output docente.html
banco-questoes preview meu-banco/banco.json --output aluno.html --student
banco-questoes validate meu-banco/banco.json --output relatorio.json
```

## Importar no Moodle

1. Confira `report.md` e `teacher.html`, incluindo pesos, padrões e tolerâncias.
2. Em um curso de teste, abra **Banco de questões → Importar** e selecione **Moodle XML**.
3. Ative **Obter categoria do arquivo** (*Get category from file*) e importe `questions.xml`.
4. Confira categorias, enunciados, anexos e notas na instalação de destino antes de usar em uma avaliação.

As categorias são caminhos abaixo de `$course$`. IDs são exportados como `idnumber`; isso não torna reimportações idempotentes. O programa não conecta ao LMS, não atualiza questões já publicadas e não controla configurações do questionário, como comportamento de tentativas ou penalidades efetivas.

O Moodle pode normalizar espaços externos, nomes, tags e penalidades. Há avisos direcionados para essas situações, incluindo tags descartáveis ou com identidades potencialmente coincidentes, sem alterar a entrada no compilador. O segmento de categoria `top` é reservado e recusado; `Top` é distinto. Veja as observações verificadas em [Interoperabilidade](docs/INTEROPERABILIDADE.md).

A documentação do [formato Moodle XML](https://docs.moodle.org/405/en/Moodle_XML_format) e o código do Moodle 4.5 orientam a exportação. O teste de interoperabilidade deste repositório usa uma revisão fixada do Moodle, com importação e correção reais em ambiente descartável. A evidência e o escopo exatos estão em [docs/INTEROPERABILIDADE.md](docs/INTEROPERABILIDADE.md); não se promete equivalência em todas as versões ou plugins.

## Como escrever as questões

Veja o banco completo em [examples/banco.json](examples/banco.json) e o esquema em [CONTRACT.md](CONTRACT.md). O JSON tem versão, título e uma lista de questões. Texto é texto simples, não HTML. Caracteres como `<`, `&` e `>` são escapados na exportação.

```json
{
  "schema_version": 1,
  "title": "Exemplo fictício",
  "questions": [{
    "id": "logica-01",
    "type": "single_choice",
    "category": ["Treinamento", "Lógica"],
    "name": "Comparar números",
    "text": "Qual expressão é verdadeira?",
    "answers": [
      {"text": "5 > 3", "fraction": "100", "feedback": "Cinco é maior que três."},
      {"text": "5 < 3", "fraction": "0"}
    ]
  }]
}
```

| Tipo JSON | Regra de correção representada |
| --- | --- |
| `single_choice` | Uma alternativa com 100%; demais com zero ou percentual negativo aceito |
| `multiple_choice` | Pesos positivos somam 100% dentro de 0,0001 ponto percentual; ao menos uma penalização negativa |
| `truefalse` | Respostas `true` e `false`, com frações 100 e 0 |
| `shortanswer` | Padrões de resposta do Moodle; diferenciação de maiúsculas configurável por `case_sensitive` |
| `numerical` | Valor, tolerância absoluta e percentual por resposta, sem unidades |

Percentuais, pontos e números são **strings decimais com ponto**, não números JSON. São aceitos apenas os percentuais previstos pela tabela do Moodle fixada no contrato. Os pesos não são redistribuídos nem inferidos. O relatório informa quando uma soma aproximada foi aceita.

Em resposta curta, `*` é um curinga do Moodle, não um caractere literal por padrão; o compilador preserva padrões e emite aviso. Na numérica, preserva a representação decimal fornecida, mas a correção ocorre no mecanismo numérico do Moodle. Não há promessa de aritmética decimal exata no LMS.

Padrões de resposta curta com CR (`\r`), inclusive CRLF, são recusados: o parser Moodle testado descarta esse caractere e mudaria o padrão. LF e TAB internos permanecem aceitos. A ferramenta não converte um padrão de correção silenciosamente; confira a limitação observada em [Interoperabilidade](docs/INTEROPERABILIDADE.md).

## Imagens e limites

- Banco JSON UTF-8 sem BOM: até 2 MiB, 1–1000 questões e até 20 respostas por questão.
- Imagem: PNG/JPEG local, até 8 MiB e 16 milhões de pixels; caminho relativo ao banco, sem `..`, absolutos ou links simbólicos. APNG é recusado para não descartar quadros.
- Pillow decodifica a imagem, aplica orientação EXIF, reduz sem ampliação para até 1600 px e gera PNG sem os metadados originais.
- Até 2 MiB por PNG e 16 MiB de imagens normalizadas no banco; duplicações também contam. ZIP final até 96 MiB.
- Não há garantia de preservação colorimétrica entre perfis ICC nem de bytes PNG iguais entre versões de bibliotecas. Mantenha os originais separadamente.

Os originais não são alterados. A publicação local usa arquivo temporário e hard link exclusivo, de modo que o destino apareça completo sem substituir outro arquivo. O filesystem precisa oferecer hard links no diretório de saída. Isso não é um sandbox contra alterações hostis simultâneas do filesystem; veja [SECURITY.md](SECURITY.md).

## Usar como biblioteca

```python
from pathlib import Path
from banco_questoes import load_bank, moodle_xml
from banco_questoes.files import write_new

bank = load_bank(Path("meu-banco/banco.json"))
write_new(Path("questoes.xml"), moodle_xml(bank))
```

Use `load_bank` ou `parse_bank` antes de exportar. As dataclasses representam entradas já validadas, não uma fronteira de segurança para objetos construídos manualmente. `ValidationError.diagnostics` contém código, localização lógica e mensagem sem repetir conteúdo ou caminhos absolutos.

O CLI retorna 0 em sucesso, 1 para banco inválido e 2 em erro de uso, I/O ou publicação. Uma imagem ausente é um erro do banco; o arquivo JSON de entrada ausente é erro de I/O. Avisos não impedem compilação e devem ser revisados.

## Desenvolvimento e verificações

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python -m pip install build==1.6.1
python -m build
python scripts/check_release.py
```

A CI executa domínio, mídia, exportação e CLI em Python 3.11–3.14 no Linux e 3.14 no Windows. O consumidor real Moodle é um teste separado com Docker, fonte e imagens fixadas. O teste usa somente dados fictícios, sem portas expostas ou conta institucional. Veja instruções e resultados em [docs/INTEROPERABILIDADE.md](docs/INTEROPERABILIDADE.md).

Wheel/sdist são conferidos e o wheel é instalado fora do checkout para exercer os comandos e os recursos do exemplo. Para contribuir, veja [CONTRIBUTING.md](CONTRIBUTING.md).

## Licenças

Código, documentação e exemplo original sob [MIT](LICENSE). Pillow é uma dependência externa sob sua própria licença. Moodle é um consumidor de teste GPL-3.0-or-later, baixado separadamente; seu código não é incorporado ao pacote MIT. Referências e avisos estão em [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
