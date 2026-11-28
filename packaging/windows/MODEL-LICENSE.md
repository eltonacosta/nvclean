# RNNoise v0.2 — licença do modelo não confirmada

Investigação somente leitura em 28/11/2026. **A redistribuição do instalador ou
de fontes contendo o modelo permanece limitada por uma licença não esclarecida.**
Não é conclusão de proibição legal; é ausência de autorização explícita
confirmada para os pesos separados. Não substitui análise jurídica.

## Evidências oficiais examinadas

- [COPYING no commit v0.2](https://github.com/xiph/rnnoise/blob/904a876dce1f9ab8860c0a5000ed151f9f6eef58/COPYING):
  texto BSD-3-Clause e copyrights; não identifica explicitamente o arquivo de
  pesos baixado separadamente.
- [README no mesmo commit](https://github.com/xiph/rnnoise/blob/904a876dce1f9ab8860c0a5000ed151f9f6eef58/README):
  confirma que autogen baixa os modelos da Xiph porque são grandes para Git;
  descreve modelos distribuídos e datasets públicos, sem declarar licença dos
  pesos. Disponibilidade pública de treino não concede licença do modelo.
- [model_version](https://github.com/xiph/rnnoise/blob/904a876dce1f9ab8860c0a5000ed151f9f6eef58/model_version),
  [download_model.sh](https://github.com/xiph/rnnoise/blob/904a876dce1f9ab8860c0a5000ed151f9f6eef58/download_model.sh):
  ligam v0.2 ao `rnnoise_data-0b50c45.tar.gz` no servidor oficial.
- Arquivo oficial baixado e inspecionado, SHA256
  `4ac81c5c0884ec4bd5907026aaae16209b7b76cd9d7f71af582094a2f98f4b43`:
  cinco membros (checkpoint `.pth`, dois pares `.c/.h`), nenhum documento
  LICENSE/COPYING; generated C/header não contém declaração de licença.
  Hash prova identidade dos bytes obtidos, não permissão.
- [Issue upstream #284](https://github.com/xiph/rnnoise/issues/284) aberta;
  [pergunta específica sobre 0b50c45](https://github.com/xiph/rnnoise/issues/284#issuecomment-5823930549).
  Consulta via GitHub MCP retornou dois comentários, ambos de terceiros,
  sem resposta dos mantenedores esclarecendo licença.
- [Issue upstream #286](https://github.com/xiph/rnnoise/issues/286): pergunta
  licença comercial/redistribuição dos pesos; zero comentários na consulta.
- [README do servidor](https://media.xiph.org/rnnoise/README.txt): CC0 refere-se
  a áudio contribuído para treino, não afirma licença dos pesos gerados.

Tratamentos por distribuições e outros projetos não foram considerados uma
declaração do titular. Nenhuma issue/comentário foi publicado nesta investigação.

## Consequência e próximo passo

Os testes locais e correções de código podem prosseguir sem alegar liberação
para distribuir o modelo. Não publicar binário/modelo/fonte com pesos até o
integrador obter termos explícitos aplicáveis do upstream ou análise de licença
adequada. Outra opção exige decisão de arquitetura: selecionar modelo com
termos inequívocos e repetir build/ABI/DSP/qualidade; não trocar silenciosamente
v0.2 por v0.1.1 nem presumir compatibilidade. Nenhum envio externo é autorizado
por este documento ou pelo workflow artifact-only.

O workflow Windows bloqueia upload por padrão: exige build/testes bem-sucedidos
e autorização documentada, seja pela variável de repositório
`NVCLEAN_WINDOWS_DISTRIBUTION_APPROVED == 'true'`, seja pelo arquivo versionado
`packaging/windows/DISTRIBUTION_APPROVED`. Para 1.4.0, o dono registrou a
autorização nesse arquivo, limitada ao release `v1.4.0`; o esclarecimento da
licença dos pesos continua pendente. Sem autorização, binário/fontes/modelo
ficam só no runner temporário, com aviso no resumo e sem artifacts, anexos,
logs ou caches com conteúdo do modelo. Este gate não altera publicação Linux nem concede aprovação
de código/áudio, assinatura ou autorização geral para publicar.
