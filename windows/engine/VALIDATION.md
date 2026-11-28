# Evidência local — 2026-11-28

Base `67f4844964b46fe494b60bf731096ef5b3ab5dcc`, clone independente
`/data/OpenBot/Agents/agent-58e0d39f-e987-4abe-bd96-be56e439ee94/nvclean-windows-engine`,
branch `feat/windows-backend`. Mudanças autorais somente `windows/engine/**`.

Host Linux ARM64/Python3.12, inicialmente sem CMake/C++. Para verificar de verdade,
baixei pacotes públicos Ubuntu com índices assinados/verificação apt, em diretório
próprio, **download-only**, depois extraí com `dpkg-deb -x` (não executei scripts
de instalação). Não instalei ferramenta global nem serviço. Um primeiro apt
download-only falhou por lock/permissão; resolvido com Debug::NoLocking, mantendo
somente download. Update reportou limpeza de cache global negada, sem apagar.

Ferramentas/builds/logs retidos fora do Git em diretório irmão
`/data/OpenBot/Agents/agent-58e0d39f-e987-4abe-bd96-be56e439ee94/nvclean-build-tools`:
GCC13 ARM64, MinGW13 x64, CMake3.28.3, make4.3. Artefato de cross-build é
MSVCRT (não o pacote final UCRT64). Não executei EXE Windows/Wine.

## Comandos executados e resultados

Os comandos abaixo usam T como o diretório absoluto de ferramentas acima;
PATH aponta `T/sysroot/usr/bin`, LD_LIBRARY_PATH `T/sysroot/usr/lib/aarch64-linux-gnu`.
O link sysroot/lib→usr/lib foi criado **só nesse sysroot** para layout Ubuntu merged-usr.

```bash
cmake -S windows/engine -B "$T/build-native" \
  -DCMAKE_CXX_COMPILER="$T/sysroot/usr/bin/aarch64-linux-gnu-g++-13" \
  -DCMAKE_CXX_FLAGS="--sysroot=$T/sysroot -L/usr/lib/aarch64-linux-gnu" \
  -DCMAKE_MAKE_PROGRAM="$T/sysroot/usr/bin/make" \
  -DNLOHMANN_JSON_INCLUDE_DIR="$T/include" -DBUILD_TESTING=ON
cmake --build "$T/build-native" -j2
ctest --test-dir "$T/build-native" -V
```

Resultado: build completo; CTest **1/1 passou**, **216105 assertions**.
Protocolos/valores negativos, IDs safe/chaves duplicadas/UTF8, fallback output
>64KiB completo, HRESULT hexadecimal, estado on/off/restauração/waiting, seleção
antifeedback, FIFO e pacotes1/127/441/480/512/1024, DSP fake/alinhamento/escala/
mono-estéreo/NaN/reset, config serializada e arquivo fictício isolado.
Clocks **simulados** -500/+500ppm por1800s: convergência para -500/+500ppm,
erro transitório máximo149.698frames; bounds±1000ppm/slew100ppm/s conferidos.
Esses números são de simulação, não latência/ganho/qualidade de áudio.

```bash
cmake -S windows/engine -B "$T/build-win64" \
  -DCMAKE_SYSTEM_NAME=Windows \
  -DCMAKE_CXX_COMPILER="$T/sysroot/usr/bin/x86_64-w64-mingw32-g++-posix" \
  -DCMAKE_CXX_FLAGS="-I$T/sysroot/usr/x86_64-w64-mingw32/include" \
  -DCMAKE_MAKE_PROGRAM="$T/sysroot/usr/bin/make" \
  -DNLOHMANN_JSON_INCLUDE_DIR="$T/include" -DBUILD_TESTING=ON
cmake --build "$T/build-win64" -j2
x86_64-w64-mingw32-objdump -p "$T/build-win64/nvclean-engine.exe"
```

Resultado: engine/platform/core-tests/platform-tests **compilaram e linkaram**
para Windows x64. Último build sem warnings. PE imports: ADVAPI32,AVRT,KERNEL32,
msvcrt,ole32; RNNoise é carregada dinamicamente, portanto não aparece nos imports.
SHA256 desse EXE local (não distribuído):
`7c740788090e99f1622db1a96e62ca77bbe72b6b82d2a19f909b02a4923e93a1`.
Erros iniciais corrigidos: GUIDs SDK/link archive, MinGW std::thread native_handle
não é Win32HANDLE (substituído por thread id+OpenThread).

Núcleo gerou quatro fixtures NDJSON (`nvclean-core-tests --fixtures`), aceitas
pelo validador de subconjunto do contrato f07ee90; não é validação Draft completa.
Import Python acidentalmente criou __pycache__ na árvore do Arquiteto: removi
somente o .pyc criado por esta execução e o diretório se vazio; a checagem seguinte
usou `python3 -B`. Nenhuma alteração de fonte/commit no checkout do Arquiteto.
Sintaxe `tests/stdio_tests.py` conferida com ast.parse, sem executar subprocessos.

## Não executado / gates pendentes

- Windows CTest: persistência Win32 real, stdio/EOF/pipe saturado, shutdown3s,
  RNNoise real/self-test. Testes existem, mas **não executados neste Linux**.
- RNNoise real/alinhamento: fixture dinâmica implementada, fake passou; delay
  real não medido. Nenhuma afirmação de960samples real ou de DSP funcional.
- WASAPI/COM real, CABLE/consumidor, Windows11x64/UCRT64, GUI/JobObject,
  permissões/ocupado/desconexão/suspend/resume, 44.1/48/96k, hardware drift30min,
  qualidade/latência/ganho, instalador e antivírus/SmartScreen.
- Revisão independente e QA necessários. Riscos/decisões conservadoras no README.

Não houve captura/gravação, processo persistente, serviço, porta, driver, segredo,
push/PR/merge/tag/Release/deploy. Cache de download/build/logs permanece no
diretório próprio de ferramentas; fixtures temporárias de teste Linux removidas
pelo teste. Não houve mudanças nas árvores Linux ou checkout base.

## Adendo: gate self-test real v1

Pedido adicional CI implementado após o commit base: `SELF_TEST.md` documenta
shape exato. self-test agora inclui origem absoluta/hash SHA256 do arquivo DLL
real carregado, exports/ABI/modelo, delay medido/correlação e5 fixtures com hashes,
finitude/peak/RMS/comparação de escala/bypass contra referência independente.
Gate `tests/validate_self_test_report.py` compara hash/origem com DLL do staging,
exige5 testes e rejeita sucesso mínimo ou fixtures inválidas. Não é atestação
contra executável malicioso e não substitui execução Windows do binário revisado.

```bash
python3 -B -m unittest discover -s windows/engine/tests -p 'test_self_test_report.py' -v
```

Resultado:2 testes passaram, com casos negativos de `{ok:true}` sozinho,
hash/evidência ausente, fixture falha/omitida, escala errada, NaN/silêncio.
São **fixtures fictícias do validador**, não resultado DSP. Rebuild Linux+CTest
1/1/216105 assertions novamente passou. Cross-build Windows completo novamente
passou sem warnings, incluindo CNG/bcrypt e self_test.cpp. SHA256 atual EXE
`3f5cb3e3318ead48e74483f1467897a7b656e4f6f4a7f73b93b816c7f8284ac9`
(substitui hash anterior). Import adicional bcrypt.dll/System32.
Self-test real DLL, hash CNG e teste vetor conhecido SHA256 Windows foram apenas
compilados, **não executados**. Nenhum áudio/Windows real autorizado ou usado.

## Adendo: revisão D01/D02/D03/D04/R01 + QA04

- D01: completion event do worker separado de ACK; `complete_stop` reconhece
  cancelamento/EOF e espera cleanup limitado, sem enviar stop a worker morto.
  shutdown pendente pode responder idle pelo pipe saudável. Worker shutdown tem
  limite1500ms; vencido, termina somente próprio processo com falha.
- D02: métricas expendáveis separadas de ACK/fault crítico; terminal latch imutável
  com publicação release/acquire sobrevive filas cheias. Serial sequence impede
  métricas running antigas de sobrescrever erro. Drain entre todos requests,
  não apenas quando stdin vazio. Fila crítica saturada cancela áudio/falha terminal,
  não anuncia disponibilidade velha. Nenhum JSON/mutex no produtor de áudio.
- R01: removido OpenThread. Thread IO duplica seu próprio HANDLE, conclusão por
  evento. CancelSynchronousIo com deadline absoluto500ms, nunca join sem término
  confirmado; duplicação/cancelamento irrecuperável termina próprio processo.
  Não TerminateThread, não detach/release COM em voo, não mata processo alheio.
- D03: produtor/consumidor alinhados em RNNOISE_ROOT/native/rnnoise.dll. Teste real
  de configure+cross-build com arquivo **fictício não executável** nesse caminho
  conferiu cópia byte-idêntica no output/native. Não representa DLL real validada.
- D04: contrato4ec5ee27 lido. Todas SetSampleRate na thread controle MTA sem MMCSS;
  GetService/Release permanecem no owner. Nominal/reset500ms fora MMCSS/packet,
  stop streams antes join500ms, lifetime serviço até join. Canal atômico limitado
  serial/generation/requested/applied/HRESULT, limites/slew no controle pelo tempo
  real entre sucessos. Falha latched/wake, heartbeat timeout, sem aguardar no áudio.
  COM travado→fatal próprio processo mantendo referências, não cleanup inventado.
- QA04:4096 é limite de **Unicode scalars**, não bytes/UTF16 units. Parser/config/
  enumeração/comando auditados; buffers8193wchar acomodam4096emoji, sem truncar ID.
  UTF8/surrogate/overlong inválidos rejeitados. Wire continua65536bytes.
- Gate selftest: RMS normalizado agora>1e-7 também no validador/negativo1e-8.

Comandos de rebuild native/cross e CTest acima repetidos após correções.
Resultado atual: **CTest2/2 passou**, core216118assertions + lifecycle fake
(EOF+shutdown ativo/idempotente; filas métricas32/crítica64 cheias+falha terminal+
10000status sem estado velho; falha handle/cancelamento por injeção/deadline;
clock thread IDs/init/uninit/nominal/reset/slow-call/generation/COMfail/slew).
Não são testes de Controller Win32/COM real: políticas/classes de produção são
injetadas em fakes portáveis, e teste stdio Windows segue não executado.
Python validador2/2 passou com negativo RMS adicional. Cross-build todos targets
Windows x64 passou sem warnings; SHA256 EXE atual
`8efcd8ccf52df0a46a00373da18d96439566833f5b89597b85c61a781b7c6163`.
Últimos logs nos mesmos arquivos native-test.log/cross-build.log no diretório próprio.
Não executei Windows, pipe saturado Win32 real, cancelamento OS real, COM real,
DLL RNNoise real, áudio real ou instalador; revisão independente ainda necessária.

## Adendo: D01 residual — EOF entre precheck e admissão

`admit_command` distingue fila realmente cheia (E_BUSY) de recusa por cancelamento
(aguarda completion1500ms, não ACK). `complete_stop` também reavalia cancelamento
se a chamada do comando lança erro depois do precheck; só confirma stop quando
completion foi observada. Controller deixa flags disponíveis/conectados false ao
entrar stopping. Falha sem cancelamento restaura snapshot anterior; timeout de
cleanup fica error/indisponível, nunca stopping+availabletrue.

Teste determinístico novo usa as funções de produção: precheck vê worker vivo,
submit injeta EOF e recusa; houve exatamente1submit e1completionwait, nenhum E_BUSY
ou ACK aguardado. Negativos: E_BUSY real sem cancelamento é preservado e não espera
completion; erro durante command seguido de EOF também observa completion.

Repetidos: build-native/CTest **2/2 passou**, core216118assertions e lifecycle fake;
Python gate **2/2 passou**; cross-build completo Windowsx64 **sem warnings**.
SHA256 atual EXE `58b7733a703df0709bb0848ceae08889b7f03856102a39d4e2592fcca397574b`.
Não executei Controller Win32/pipe real/Windows/DLL/áudio; reteste independente
necessário. Sem publicação/push/processo persistente, somente árvore engine.

## Adendo: D01 prazo total não renovável

CleanupDeadline de produção agora é compartilhado pelo stop/shutdown, EOF, worker,
IO/flush e supervisor próprio:2s absolutos desde primeira fase. E_TIMEOUT em
admit_command não repete completion em complete_stop. Cada wait usa apenas
remaining; input/output/clock join usam min(limite local,remaining). Supervisor
independente fataliza somente próprio processo ao vencer prazo mesmo se owner
COM estiver preso; referências não são liberadas concorrentes nem cleanup alegado.
Prazo terminal separado só diminui/nunca é apagado por clear de stop normal,
evitando renovação em EOF concorrente. Supervisor permanece até destruição final.

Regressão usa relógio monotônico falso injetado em CleanupDeadline e funções
complete_stop/admit_command de produção. Worker nunca completa: precheck vivo,
submit injeta EOF,1wait/2000ms totais, E_TIMEOUT não gera segundo wait; cleanup
posterior tem remaining0. Cancelamento nas4fases simuladas totaliza2000ms, não
4novos budgets. Teste terminal versus clear concorrente preserva deadline anterior.
Não mede APIs Windows ou agendamento OS; o fatal Win32 real não foi executado.

Limites não cobertos por execução real: Controller completo/stdioWin32,
DuplicateHandle/CancelSynchronousIo/WriteFile saturado, Event/Wait/Stop/Reset/Release
COM preso, TerminateProcess/JobObject, escalonamento supervisor e teardown GUI3s.
Fakes cobrem relógio/admissão/fila/completion/controle emprestado; não provam latência
de encerramento sob driver/kernel real. Cross-build valida compilação/link somente.

Rebuild final: CTest2/2 passou/core216118assertions; Python gate2/2 passou;
cross-build todos targets passou, busca de warning/error sem matches (grep exit1
significa ausência de matches, não falha do build). SHA256EXE atual
`190e5ce089a2f3e562c6b164e74d21ac51b65186e5e67822e2ffe61290b39213`.

## Adendo: falhas do CI real — calibração e fechamento de pipe

Log fornecido em Shared/Transfers/e4fa34fd-be3c-4258-8b6f-4337a5bcbeb0/pasted-text.txt
foi lido: build UCRT64 completo,3/5CTest passaram, fixture de calibração recusou
DLL real carregada e stdio finalmente levantou EINVAL no fechamento de stdin.
Não tratei o CI anterior como sucesso completo.

### Reprodução DSP real disponível (Linux ARM64, offline)

RNNoise fonte oficial obtido em diretório próprio por git e fixado ao commit
`904a876dce1f9ab8860c0a5000ed151f9f6eef58`. Modelo oficial baixado HTTPS, SHA256
**revalidado** `4ac81c5c0884ec4bd5907026aaae16209b7b76cd9d7f71af582094a2f98f4b43`;
lista de tar inspecionada e somente src/rnnoise_data.c/h extraídos. Nenhum .pth
executado, script download_model/autogen não executado. Compilação manual somente
fontes C listadas em Makefile.am. A versão pinada omite os_support.h em ARM64;
header local de compatibilidade define apenas OPUS_CLEAR via memset, usado por
vec_neon.h. Não altera inferência/modelo/matemática e não integra o produto Windows.
GCC cc1 ausente foi resolvido com pacote Ubuntu cpp-13-aarch64-linux-gnu baixado/
verificado/extrato no sysroot próprio, sem instalar globalmente.

```bash
# No diretório próprio nvclean-build-tools; T/PATH/LD_LIBRARY_PATH como acima.
aarch64-linux-gnu-gcc-13 --sysroot="$T/sysroot" -L/usr/lib/aarch64-linux-gnu \
  -O2 -fPIC -shared -I rnnoise-native -I rnnoise-source/include -I rnnoise-source/src \
  rnnoise-source/src/{denoise,rnn,pitch,kiss_fft,celt_lpc,nnet,nnet_default,parse_lpcnet_weights,rnnoise_data,rnnoise_tables}.c \
  -lm -o rnnoise-native/librnnoise.so
cmake --build "$T/build-native" --target nvclean-rnnoise-offline-probe -j2
"$T/build-native/nvclean-rnnoise-offline-probe" "$T/rnnoise-native/librnnoise.so"
```

SHA256 .so executada `f57693f022c2d86e8a6269bdeb599a7cb02879c6cce8e84215ed04e911464772`.
Probe de produção calibrate/Dsp, **não fake**: fixture voiced-marker-v2 delay
**medido960**, correlação0.9302013699333559, pico distante0.8022328574261349,
margem distante0.12796851250722097, margem vizinho0.001917026586295667.
Comparações bypass mono→stereo/stereo e wet mono→stereo/stereo contra referência
direta independente real: max_abs_error0, RMS respectivamente0.137607/0.137531 e
0.137154/0.137061, finitos. Medidas da fixture offline, não ganho/qualidade/latência.

Causa: rede suprime ruído da fixture anterior; sinal denoised é limitado em banda
e pico vizinho não é alias independente. Corrigida fixture com harmônicos
sintéticos/pitch/envelope modulados+marcador pseudoaleatório e referência highpass
v0.2 sem atraso artificial. Busca completa0..1920; gate corr>=.65, diferença fora
±8samples>=.05, diferença vizinho>=.0001. Não fixou delay960 nem apenas reduziu
limiar até passar ruído. Casos fake delay480, silêncio/NaN reforçam busca/recusa.
SELF_TEST.md e validador exigem fixture_id/margens novas aditivas em report_version1.

### Pipe e regressões

close_exited_pipe tolera somente EINVAL/EPIPE/EBADF **após wait/kill+wait**; EACCES
e outros erros continuam falhando. Asserções de processo stalled (returncode!=0,
prazo<10s) e snapshots não mudaram. Teste portable injeta erros de close; não
equivale a reproduzir handle Windows real.

```bash
python3 -B -m unittest discover -s windows/engine/tests -p 'test_*.py' -v
cmake --build "$T/build-native" -j2
ctest --test-dir "$T/build-native" -V
cmake --build "$T/build-win64" -j2
```

Resultados: Python4/4 passou; CTest Linux2/2 passou/core216121assertions; probe
RNNoise real acima passou; cross-build Windows todos targets sem warnings.
SHA256 EXE cruzado atual `f568db5fd7783c5fd3c9a251cc8464f4d6176614be712e7c0ce9d64ba14ee2d5`.
Logs/probe/fontes/modelo/cache ficam no diretório próprio de ferramentas. Nenhum
processo persistente/captura/gravação/driver/push/PR/merge/produção foi realizado.

**Limites:** não executei DLL Windows/UCRT64, CTest completo Windows, pipe real
Win32, self-test.exe/doctor.exe nem áudio real. A evidência adicional é RNNoise
real **Linux ARM64**, não passa o gate Windows automaticamente. Integrador deve
repetir CI/validador atualizado e revisão/QA antes de aprovar publicação.
