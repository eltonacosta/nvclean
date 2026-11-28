# nvclean-engine (Windows, implementação local)

Estágio: motor implementado, núcleo testado no Linux ARM64 e compilação cruzada
Windows x64 realizada. **Não validado como Windows funcional**: nenhum EXE foi
executado no Windows, nenhuma DLL RNNoise Windows nem áudio real foram testados.
Linux existente não foi modificado. Contrato lido: `windows/contracts` do
Arquiteto, revisão `f07ee905b7ced678000ee894dfbf574481cc2fdb`.

## Build sem downloads implícitos

Com compilador Windows x64 C++17 e SDK disponíveis (MSYS2 UCRT64 é o alvo do
empacotamento), nlohmann/json **3.11.3** e RNNoise **v0.2** já preparados:

```powershell
cmake -S windows/engine -B build/windows/engine -G Ninja `
  -DRNNOISE_ROOT=C:/msys64/ucrt64 `
  -DNLOHMANN_JSON_INCLUDE_DIR=C:/deps/json/include `
  -DNVCLEAN_VERSION=1.3.0 -DBUILD_TESTING=ON
cmake --build build/windows/engine --target nvclean-engine nvclean-core-tests nvclean-platform-tests
ctest --test-dir build/windows/engine --output-on-failure
```

`RNNOISE_ROOT/native/rnnoise.dll` é copiada para `<exe>/native/rnnoise.dll`.
DLLs transitivas devem ser auditadas/copied pelo empacotador nesse mesmo diretório.
Sem RNNOISE_ROOT, o motor compila sem DLL mas self-test/start falham explicitamente.
O build não obtém código/modelos pela rede. Header json usado na checagem local:
SHA256 `9bea4c8066ef4a1c206b2be5a36302f8926f7fdc6087af5d20b417d0cf103ea6`.

## Uso

```powershell
.\nvclean-engine.exe --version
.\nvclean-engine.exe devices --json
.\nvclean-engine.exe doctor --json
.\nvclean-engine.exe self-test --json
.\nvclean-engine.exe serve --stdio
```

`serve` não abre áudio ao iniciar. VB-CABLE é dependência externa pré-instalada,
nunca redistribuída. Selecionar explicitamente mic físico e CABLE Input (render);
consumidor usa CABLE Output. `start` inicia bypass; `on` restaura último mix positivo.
Somente `start`, `mic` e reconexões de sessão previamente iniciada abrem streams.
`doctor`, `devices`, `hello` e self-test não capturam. stdout é só NDJSON na sessão;
diagnóstico textual vai para stderr. One-shots JSON não têm envelope/id.

DLL: caminho absoluto, busca só `native`/System32, quatro exports cdecl e frame480;
modelo padrão `create(NULL)`. A fixture de alinhamento usa voiced-marker-v2 sintético,
busca atraso 0..1920 por correlação e recusa resultado fraco/ambíguo. Portanto não
codifica 960 como se estivesse medido; snapshot inicial informa 0 (ainda não medido).
Não há modelo externo nem caminho DLL fornecido por request.

Worker COM único possui captura/render WASAPI shared float32/48k, conversão Windows,
clocks ajustados por thread de controle MTA sem MMCSS, FIFOs fixas, prioridade MMCSS opcional, estados DSP
independentes por canal e rampa480. Bypass continua avançando RNNoise. Underflow
preenche silêncio, overflow limpa pipeline/queues junto e reinicia em silêncio.
Perda do cabo encerra captura também; IDs nunca são substituídos por padrão.
Notificações apenas sinalizam um flag/evento; COM não é usado no callback.

IO separado do áudio, filas limitadas; writer16 linhas/1MiB e deadline absoluto1s
por linha, com cancelamento de WriteFile. Falha de stdout cancela áudio e encerra,
sem alegar entrega de resposta parcial. Erro de resposta >65536 vira E_INTERNAL
com mesmo id e snapshot completo, nunca enumeração truncada. IDs repetidos/JSON
irrecuperável encerram com2. EOF cancela worker sem esperar JSON/flush.
EOF+shutdown pendente observa conclusão de cleanup sem enfileirar ACK a worker
encerrado. Falhas terminais têm latch confiável independente da fila de métricas;
dispatcher drena entre requests e ignora relatos antigos por sequence.
IO usa handle duplicado da própria thread (sem OpenThread) e conclusão por evento;
cancelamento tem prazo absoluto500ms. Se OS/COM não concluir, encerra somente o
próprio processo com falha: não promete cleanup/flush completo nem libera COM em voo.
Stop/EOF/shutdown/IO/worker/flush compartilham deadline absoluto2s, não esperas
renováveis por fase; supervisor próprio continua ativo até teardown final. Prazo
terminal de EOF nunca é apagado pelo fim de um stop normal concorrente. Esses
limites são políticas testadas com relógio fake; deadline Win32 real não foi medido.

Clock: GetService/Release continuam no worker, ponteiro emprestado apenas à thread
MTA controle enquanto viva; nunca AddRef/Release no controle. Nominal/reset têm
handshake500ms fora MMCSS/packet loop; stop para streams antes de join500ms. Alvos
coalescidos/geração/serial/applied+HRESULT atômicos, slew pelo tempo real de sucesso.
Somente controle chama SetSampleRate; timeout fatal mantém owner vivo até exit.

Só motor grava `%LOCALAPPDATA%/nvclean/config.json`, sem ON persistido. Escrita
tmp+flush+replace; original inválido preservado e não sobrescrito. Sem daemon,
porta, serviço, autostart ou controle de outro processo. Mutex Global por SID
impede sessões de áudio paralelas do mesmo usuário; não mata outro motor.

## Evidências e limitações

Consulte `VALIDATION.md`. Testes Linux são de domínio/protocolo, DSP **fake**, FIFO,
config serializada e clock **simulado**, não evidência de WASAPI/áudio/RNNoise real.
Windows CTest inclui persistência isolada, self-test DLL real e, quando Python3.12
é encontrado, testes stdio/EOF/pipe saturado sem abrir áudio. Não marcar esses
testes como passados sem executá-los no Windows com DLL empacotada.

Relatório real self-test v1, evidência de origem/hash DLL e gate CI estrito:
`SELF_TEST.md` e `tests/validate_self_test_report.py`. `{ok:true}` sozinho é
rejeitado; cinco fixtures reais e respectivas medidas são obrigatórias.

Pontos ainda exigem revisão/validação e podem requerer ajuste antes do aceite:

- Critério de CABLE é deliberadamente conservador (endpoint/interface/container),
  não autenticação criptográfica de driver; nome localizado/diferente pode recusar.
  Metadados desconhecidos não provam que toda fonte é física; feedback externo
  continua possível. Endpoints sem formato legível são omitidos, não fabricados.
- Troca de mic valida metadados primeiro, fecha anterior e abre novo; se falhar,
  tenta restaurar IDs anteriores. Não faz abertura paralela make-before-break.
- Reconexão tenta IDs em1/2/4/8s, no máximo quatro tentativas; nova tentativa
  explícita via reconnect. Notificação sinaliza verificação, não reset de orçamento.
- Contadores da sessão lógica acumulam reconstruções de Session (mic/reconnect);
  essa composição exige teste de integração Windows além dos testes do núcleo.
- Overflow descarta toda FIFO por segurança, não apenas frames até20ms. Reiniciar
  estado RNNoise exige alocação com streams pausados, fora do loop de pacotes.
- Startup DLL/correlação roda na inicialização de Session; cleanup pode esperar
  essa operação CPU-bound. O alvo2s/timeout4s ainda precisa medição no Windows.
- Sem teste de máscara multicanal exótica, permissão, ocupado, suspend/resume,
  driver real, delay/correlação da DLL Windows, latência ou drift de hardware30min.
  RNNoise v0.2 real em biblioteca Linux ARM64 foi exercitado offline após falha
  CI da fixture anterior; medidas não certificam DLL/toolchain Windows.
- Cross-build local usa MinGW/MSVCRT apenas para checar compilação/link. Não
  substitui build UCRT64/Windows11x64 do workflow, instalador nem revisão independente.

Nenhum segredo, publicação, push, driver, instalação global ou serviço foi usado.
