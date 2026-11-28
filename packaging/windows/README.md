# Build Windows — preparado, não validado em Windows

Alvo inicial: **Windows 11 x64**, hipótese técnica, sem suporte comprovado.
Sem ARM64/x86/WSL. A CI compila em `windows-2022` (Server 2022); isso não
declara suporte ao Server. Linux e AppImage não são alterados.

## Entradas de integração obrigatórias

- `windows/engine/CMakeLists.txt`: C++17/UCRT64, target `nvclean-engine`, CTest
  offline, parâmetros `RNNOISE_ROOT`, `NLOHMANN_JSON_INCLUDE_DIR`, `NVCLEAN_VERSION`.
- `windows/gui/main.py`: Python 3.12/tkinter, busca motor ao lado de
  `sys.executable` congelado; flag `--smoke-test` cria/destrói Tk e faz
  hello/shutdown do motor sem `start`/captura. Falhas retornam exit diferente de 0.
- CLI motor: `self-test --json` exit 0 + `{ok:true,...}` com DLL real offline;
  `doctor --json` exit 3 sem cabo e objeto direto contendo checks/E_CABLE_MISSING;
  nunca abrir streams nos testes. Backend é dono desses testes e do ABI.

Ausência de qualquer entrada é erro, não um build aprovado com arquivos vazios.

## Preparação e execução

Exige máquina/runner Windows x64 limpa, PowerShell **7**, Git, Python 3.12
para bootstrap e MSYS2/UCRT64 existente com pacotes verificados pelo pacman:
`autoconf automake libtool make mingw-w64-ucrt-x86_64-gcc
mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja`.
Não desabilitar verificação de assinatura de pacotes. O workflow prepara esse
ambiente só no runner temporário; o script não instala toolchain globalmente.

```powershell
$env:MSYS2_ROOT = 'C:\caminho\msys64'
pwsh -File packaging/windows/build.ps1 -Version 1.4.0
pwsh -File packaging/windows/smoke-test.ps1 -Version 1.4.0
```

`powershell.exe` 5.1 não é suportado por este script; usar `pwsh` 7. O build
precisa de rede HTTPS para dependências públicas; nunca usa segredos. É
obrigatório usar árvore de build nova: não apaga builds ou preferências
existentes. Inspecione o diretório antes de limpar manualmente uma execução.

CPython **3.12.10** é a última 3.12 com instalador oficial de manutenção regular
e foi escolhido para casar com o contrato, não por ser a última correção de
segurança. PyInstaller **6.12.0** e hooks **2025.1** têm wheels Windows/Python3.12
e dependências transitivas fixadas com SHA256. Inno **6.4.3** tem instalador
oficial fixado por SHA256, sem recursos 7.x implícitos. Esses pins necessitam
revisão periódica de segurança; atualização é explícita, não automática.
O build usa CPython 3.12.10 oficial previamente preparado (na CI, setup-python)
com Tcl/Tk; não reinstala ou remove o Python do usuário. Cria venv local.
Instala Inno só na sua árvore, por usuário, sem atalhos e tenta desinstalá-lo
em `finally`. Recusa registro Inno 6 por usuário já existente. Logs/cache e
saídas ficam em `build/windows/`. Não executar simultaneamente com instalação
interativa de Python/Inno nem sobre instalação real de mesma versão: use
runner/conta de build isolado. O usuário final não precisa dessas ferramentas.

Fontes/modelo/JSON/Inno/instalador Python/wheels têm hashes reais no lock.
`dependencies.py` verifica **antes** de extrair/executar; falha em cache
corrompido sem substituí-lo silenciosamente. Extração rejeita links, paths
absolutos/traversal e arquivos especiais. O modelo vem do HTTPS oficial Xiph,
SHA256 `4ac81c5c0884ec4bd5907026aaae16209b7b76cd9d7f71af582094a2f98f4b43`;
hash fixa os bytes obtidos, não constitui assinatura independente do autor.
Autotools/GCC rodam apenas depois da preparação verificada. Sem `-march=native`,
AVX obrigatório, downloads do CMake ou modelo em tempo de execução.

Actions estão fixadas por commit. **MSYS2 e imagem do runner são rolling**:
pacotes têm assinatura verificada, versões reais ficam no manifesto, mas o
build não é bit-a-bit reproduzível. Não há hash inventado de pacotes futuros.
Fontes de toolchain/sysroot/Windows SDK são pré-requisitos externos; os runtimes
GCC distribuídos usam a exceção de runtime, com avisos preservados.

**Licença dos pesos não confirmada:** a investigação de fontes oficiais não
encontrou declaração explícita para o modelo v0.2 separado. Ver
[`MODEL-LICENSE.md`](MODEL-LICENSE.md). Hash/COPYING do código e áudio de treino
CC0 não bastam para concluir permissão. Distribuição binária/modelo permanece
limitada por esse esclarecimento; não impede corrigir/testar código local.

O upload na CI fica **desligado por padrão**. Ele só acontece quando há
autorização documentada de uma das duas formas: variável de repositório
`NVCLEAN_WINDOWS_DISTRIBUTION_APPROVED == 'true'` **ou** arquivo versionado
`packaging/windows/DISTRIBUTION_APPROVED`. Sem qualquer uma delas, push/PR/execução
manual fazem build/testes, mas não disponibilizam setup, fontes ou modelo; o
resumo do run mostra o bloqueio e os arquivos ficam só no runner temporário.
Não anexar modelo/binário/fontes em logs, caches, anexos ou artifacts alternativos.

Para a versão 1.4.0, o dono do repositório registrou a autorização explícita no
arquivo `DISTRIBUTION_APPROVED`, limitada a este release. Isso não esclarece a
licença dos pesos, não é autoaprovação do código, comprovação de áudio,
assinatura, permissão geral de publicação ou autorização para releases futuros.
Este código não cria nem habilita a variável e não altera o workflow Linux.

## Saídas e licenças

- `dist/nvclean-1.4.0-windows-x64-setup.exe`: único instalador Inno, **não assinado**.
- `dist/nvclean-1.4.0-windows-x64-source.zip`: fontes correspondentes exatas,
  RNNoise/modelo/JSON, fontes Python/TclTk e ferramentas Python usadas.
- `dist/nvclean-1.4.0-windows-x64-SHA256SUMS.txt`: hashes, não assinatura.

Staging em `build/windows/stage/`: EXEs, `_internal/` Python/TclTk,
`native/rnnoise.dll`, dependências UCRT64, `licenses/` e `SOURCE/`. Dependências
PE do motor também ficam ao lado do EXE se o loader as requer antes de `main`;
apenas DLLs nativas UCRT64 auditadas, nunca MSYS ou cópia de System32.
Contrato produtor/consumidor RNNoise: `RNNOISE_ROOT/native/rnnoise.dll`.
O nome Libtool versionado em `bin/` é normalizado por `normalize-rnnoise.sh`;
CMake deve consumir `native/`, não `bin/rnnoise.dll`. Antes de CTest, o build
popula `<diretório-do-engine>/native/rnnoise.dll` e suas DLLs transitivas UCRT64
via auditoria PE; a preparação não fica adiada para o staging final. O teste
de diretórios executa normalização e consumo com DLL/imports explicitamente
fictícios, não comprova loader/ABI Windows.
`SOURCE` usa arquivos rastreados da árvore integrada e o manifesto de revisão;
arquivos ignorados ou não adicionados ao Git não entram e entradas obrigatórias
ausentes impedem o pacote. Distribuir instalador e fonte juntos (GPL §6), sem
substituir por link genérico a main. Avisos completos RNNoise e ferramentas
vêm dos arquivos reais upstream; `THIRD-PARTY.txt` é índice, não substituto.

## Instalar, iniciar, parar e reverter

Instalação por usuário em `%LOCALAPPDATA%\Programs\nvclean`, sem admin,
autostart, serviço, driver, mudança de áudio padrão ou execução no final.
Abrir pelo menu inicia GUI+motor ocioso, não captura. Para áudio é necessário
VB-CABLE **já instalado pelo usuário** e seleção explícita de mic e CABLE Input;
aplicativo consumidor usa CABLE Output. Nada do VB-CABLE é embarcado/baixado.
Parar pela GUI e fechá-la encerra seu motor; comportamento depende do Backend/
Frontend integrado e ainda requer teste Windows real. Desinstalar pelo Windows
ou `unins000.exe` remove só a aplicação/atalhos; preserva driver e preferências
em `%LOCALAPPDATA%\nvclean`. Reversão: fechar, desinstalar a versão nova, instalar
o artefato anterior exato; não sobrescrever preferências com schema incompatível.

Não há certificado/AuthentiCode; SmartScreen/editor desconhecido/antivírus
podem alertar. Não desabilitar segurança para testar. Assinar/distribuir exige
autorização e credenciais protegidas adicionais; scripts não fazem isso.

## Evidência e limites dos testes

```bash
python3 -m unittest discover -s packaging/windows/tests -v
bash -n packaging/windows/build-rnnoise.sh
git diff --check
```

CI futura exige CTest com testes presentes, ABI/fixture DLL real, doctor sem
cabo exit3 e JSON, GUI congelada/TclTk, instalação/upgrade/desinstalação temporária
em path com espaços e preferências intactas. Verifica saída de processos e
não tolera falhas com `|| true`. Teste sanitiza PATH para não mascarar DLLs.
O teste de instalação recusa instalação real já registrada e mantém seus logs
em pasta temporária própria. Não roda nenhum comando `start` de áudio.

O gate de runtime exige o schema/validador integrado do contrato `b265ce3`,
verificados por SHA256, com snapshot completo e invariantes, além dos checks
nomeados do motor. Relatório parcial não passa. O self-test proposto v1 exige
DLL cdecl/modelo padrão, caminho absoluto e SHA256 iguais ao arquivo de staging,
tamanho/taxa/canais, delay medido e correlação finita acima do limiar nativo.
Exige o shape exato Backend `41ffc42`: alignment-real com 38400 amostras e os
quatro testes bypass/wet mono/stereo com 15360, canais entrada/saída exatos,
hashes válidos, assertions passed/finite, referência independente e erro≤1e-6
com tolerância1e-6 nos quatro testes. Peak normalizado≤1 e RMS>1e-7; alinhamento
usa PCM e métricas positivas. Não aceita apenas `ok:true`. Código do gate
alinhado à entrega nativa; execução real Windows/DLL permanece não realizada.
Métricas validadas são condições necessárias; só a execução real da DLL/CTest
no Windows comprova o teste nativo. A confirmação final do shape Backend deve
acompanhar integração; nenhuma fixture Python é prova de DSP real.
Cleanup só considera EXEs exatos de stage novo criado por esta execução;
preflight recusado não enumera nem termina processos de stage prévio.
Avisos são únicos por código, mesmo com mensagens diferentes; duplicatas
das seis categorias são rejeitadas pelo contrato e pelo gate de diagnóstico.

**Neste host Linux ARM64 não foram executados PowerShell/ISCC/MSYS2, CMake,
PyInstaller Windows, CI, instalador ou áudio.** Não há EXE produzido aqui.
Build verde não valida áudio: QA ainda precisa de Windows real, microfone,
VB-CABLE, app consumidor, ON/OFF/intensidade, reconexão, permissões, clocks,
latência, ≥30min sob carga e confirmação de áudio padrão/saída intactos.
