# Dependências e referências

O código deste repositório foi escrito para este projeto. A imagem de triângulo e as questões de demonstração são exemplos originais e fictícios, distribuídos sob MIT.

- **Pillow 13.0.0**: dependência de execução instalada separadamente. Decodificação e normalização de PNG/JPEG. Sua licença HPND e os avisos de seus componentes acompanham a distribuição da dependência. [Fonte e licença](https://github.com/python-pillow/Pillow/blob/13.0.0/LICENSE).
- **Moodle 4.5**: consumidor externo de teste, GPL-3.0-or-later. Fonte fixada na revisão `c0690bbc765fccacd4956452cbff3f6aacad77c5`. Não está incluída no wheel, sdist ou ZIP de fonte deste projeto. [Código](https://github.com/moodle/moodle/tree/c0690bbc765fccacd4956452cbff3f6aacad77c5), [licença](https://github.com/moodle/moodle/blob/c0690bbc765fccacd4956452cbff3f6aacad77c5/COPYING.txt).
- **Moodle PHP Apache / PostgreSQL**: imagens usadas apenas pelo teste de integração. Digests e procedimento estão em `scripts/integration/versions.json`; imagens são obtidas separadamente de seus distribuidores.
- **Moodle XML**: contrato público de interoperabilidade. A tabela de percentuais é dado de compatibilidade transcrito da interface pública `fraction_options_full`, não código GPL copiado. [Documentação](https://docs.moodle.org/405/en/Moodle_XML_format), [interface da revisão testada](https://github.com/moodle/moodle/blob/c0690bbc765fccacd4956452cbff3f6aacad77c5/question/engine/bank.php).

Não há vínculo oficial, certificação ou endosso do Moodle. As marcas pertencem aos respectivos titulares.
