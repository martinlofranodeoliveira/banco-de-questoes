# Segurança e conteúdo de avaliações

O programa lê somente o banco e as imagens relativos explicitamente referenciados. Não envia arquivos, usa credenciais, conecta ao Moodle ou faz chamadas de rede durante a execução. A instalação de dependências e o teste Docker separado exigem downloads.

`questions.xml`, `teacher.html` e o ZIP completo **contêm gabaritos e feedback**. A ausência dessas seções no caderno do aluno não remove informação que o próprio enunciado já contenha. Não publique avaliações reais nos exemplos, issues, capturas ou relatórios de teste. Os diagnósticos e relatórios de validação evitam repetir conteúdo e caminhos absolutos; isso não transforma o banco em informação pública.

PNG/JPEG são decodificados pelo Pillow fixado no pacote, com limites de bytes e pixels antes da normalização. Não são aceitos HTML fornecido pelo autor, SVG, URLs de imagem, anexos arbitrários, arquivos ZIP de entrada ou plugins de questões. A saída HTML usa escaping e CSP restritiva; isso não constitui sanitizador genérico para HTML de terceiros.

As imagens geradas aplicam orientação EXIF e removem metadados na nova codificação; nomes de imagens no XML derivam do hash do PNG. Os originais permanecem intactos e podem conter metadados sensíveis. Não existe garantia colorimétrica entre perfis.

No POSIX, imagens são abertas por descritores sem seguir links, quando essa capacidade está disponível. O caminho portátil usa verificações de segmentos, confinamento e identidade antes/depois da leitura. O programa não é um sandbox para diretórios hostis sendo alterados simultaneamente; execute sobre arquivos próprios e estáveis. Limites reduzem consumo acidental e não equivalem a uma auditoria integral de segurança.

Saídas são geradas antes da publicação e ligadas a um nome novo com hard link exclusivo; destinos existentes são preservados. O arquivo temporário usa as permissões restritas do sistema e é removido após sucesso ou erro. `init` escreve apenas arquivos conhecidos numa pasta nova e, em falha, remove somente os caminhos que criou. Não há opção `--force` nem exclusão automática de arquivos anteriores.

Para relatar uma falha, use um exemplo sintético mínimo nas issues. Nunca inclua bancos de alunos, notas reais, gabaritos reservados, credenciais ou dados institucionais.
