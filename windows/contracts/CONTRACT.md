# Contrato Windows v1 — baseline de implementação

**Estágio:** especificação, não produto testado. Base Linux examinada:
`67f4844964b46fe494b60bf731096ef5b3ab5dcc`. Windows 11 x64 é alvo inicial
de build, não suporte validado; Windows 10 22H2 x64 é candidato legado a decidir
(fora do suporte geral). ARM64, x86, WSL e macOS ficam fora desta entrega.

## Escopo e donos

- Backend: `windows/engine/**`, C++17/Win32/WASAPI, testes do motor.
- Frontend: `windows/gui/**`, CPython 3.12 x64 + tkinter/ttk, testes da GUI.
- DevOps: `packaging/windows/**`, `.github/workflows/windows.yml`.
- Integrador: integração e documentação geral; `windows/contracts/**` é a
  especificação comum (esta preparação excepcional é do Arquiteto).
- Não alterar `app/`, `scripts/linux/`, `config/pipewire/`, `src/ladspa/`,
  packaging Linux nem `appimage.yml` para realizar esta implementação.
- Sem serviço, bandeja, autostart, ON salvo, controle de outra sessão, driver
  próprio, redistribuição/instalação de VB-CABLE, publicação ou assinatura implícita.

## Ciclo de vida e semântica

Abrir GUI inicia somente `nvclean-engine.exe serve --stdio`, **sem abrir áudio**.
`hello` precede a habilitação dos controles. Usuário escolhe mic e cabo;
`start` abre ambos e inicia em **bypass**. Escolhas salvas podem preencher os
campos, nunca iniciar captura automaticamente. Sem mic salvo, exigir seleção.

| Método | Params exatos | Resultado no sucesso |
|---|---|---|
| `hello` | `{}` | objeto hello |
| `devices` | `{}` | listas capture/render |
| `start` | `{mic_id: string, output_id: string}` | snapshot completo |
| `status` | `{}` | snapshot completo |
| `on` / `off` / `toggle` | `{}` | snapshot completo |
| `intensity` | `{value: number}` | snapshot completo |
| `mic` | `{id: string}` | snapshot completo |
| `reconnect` / `stop` / `shutdown` | `{}` | snapshot completo |
| `doctor` | `{}` | objeto doctor |

Os tipos acima são descritivos; os JSON reais estão nos exemplos e no schema.
Sem parâmetros extras, valores não finitos ou coerção de string para número.
`start` em sessão já iniciada retorna `E_BUSY`; use `mic` para trocar captura.
`mic/on/off/toggle/intensity/reconnect` antes de `start` retornam `E_NOT_RUNNING`.
Sessão iniciada inclui `waiting_device`: `off/on/intensity` ajustam o pedido,
mas não anunciam áudio disponível; `reconnect` tenta somente os IDs escolhidos.

- `off`: mantém streams e voz no cabo, mix 0; não apaga último valor positivo.
- `on`: restaura `last_positive_intensity`, inicialmente 1.
- `intensity x`: finito em [0,1]; 0 equivale a off; positivo salva último valor
  positivo, solicita efeito e aplica mix. É mistura dry/wet, não força da rede.
- `toggle`: decide no motor serializado, não na GUI por status antigo.
- `stop`: fecha áudio, limpa pedido ON e mix, preserva seleção/último positivo;
  motor continua respondendo. Idempotente quando parado.
- `shutdown`: faz stop, tenta responder snapshot `idle` completo com prazo
  limitado de escrita (abaixo) e encerra; entrega não é garantida se pipe falhar.
  EOF/Ctrl+C também fazem cleanup, sem resposta inventada para EOF.
- Abrir novamente começa `idle`, `effect_requested=false`, `intensity=0`.
  `start` bem-sucedido sempre volta a bypass, sem restaurar ON.
- Erro DSP não vira bypass silencioso: silêncio + erro. Bypass só é escolha
  explícita. Desconexão conserva o pedido do efeito, não o indicador enabled.

## Wire: stdio, NDJSON e ordenação

`protocol-v1.schema.json` é JSON Schema draft 2020-12; `$defs` também permite
validar request, response, event, snapshot, device e doctor separadamente.
Cada linha UTF-8 contém um objeto JSON, terminada em LF (aceitar CRLF).
Limite de **65.536 bytes antes do LF**, incluindo CR eventual. Sem BOM,
banners ou logs em stdout. stderr é diagnóstico sem amostras de áudio.
Rejeitar chaves JSON duplicadas, NaN/Infinity, IDs fora de 1..2^53-1 e campos
desconhecidos. IDs não se repetem durante a sessão; cliente associa resposta
ao request pelo id, não por posição. Sem shell na criação do filho.

Request: `{v:1,id:N,method:"status",params:{}}`.
Resposta: `{v:1,id:N,ok:true,result:...}` ou
`{v:1,id:N,ok:false,error:{code,message,retryable,hresult},state:...}`.
Não adicionar `method` à resposta. Tipo de result é determinado pelo método
do request correspondente; esta associação é semântica, fora do schema isolado.
Mutadores devolvem **snapshot inteiro**, nunca só booleano/ack.
O limite de 65.536 bytes vale para **toda linha de saída**, não apenas requests
nem cada dispositivo. Serializar primeiro em memória, medir bytes UTF-8 antes
de enfileirar/escrever e não emitir JSON parcial. Saída compacta, sem indentação,
sem escapes Unicode desnecessários (Unicode válido direto; controles/aspas/barra
invertida escapados), números em representação round-trip curta de no máximo
24 caracteres. Rejeitar surrogates isolados. Não encurtar IDs de endpoints.

Se uma resposta inteira (inclusive devices/doctor) exceder o limite, substituí-la
por envelope **mesmo id**, ok=false, error.code=`E_INTERNAL`, message exata
`Response exceeds 65536 UTF-8 bytes.`, retryable=false, hresult=null e **snapshot
completo atual**. Não adicionamos novo error code. Não truncar lista de devices,
checks ou JSON silenciosamente; o cliente recebe falha explícita, sem resultado
parcial. Mutação já aplicada não é desfeita pela falha de serialização; state
reporta o resultado efetivo. One-shots devices/doctor não têm id: nessa falha
imprimem o objeto doctor completo, ok=false, um check error E_INTERNAL com o
mesmo detalhe e snapshot atual, exit 1, sem envelope RPC inventado.

Para garantir que o fallback caiba, schema limita message de error/warning a
128 caracteres Unicode e warnings a 6 (um por code); texto geral a 256;
IDs a 4096; contadores/taxas/dry_delay_samples/queued_ms a 2^53-1. Gerar mensagens
diagnósticas concisas, sem concatenar ID/path/stack ilimitado, e agregar avisos
repetidos por code, não descartar categorias. São exatamente seis categorias
de warning. O schema impõe no máximo uma ocorrência de cada code por
contains/minContains=0/maxContains=1, independentemente da mensagem; uniqueItems
sozinho não cumpriria essa regra. O verificador local exercita as seis categorias
com duplicatas idênticas e com mensagens diferentes e confere contagem contains.
Com serialização acima, até dois IDs de 4096 controles escapados,
seis warnings máximos, error no snapshot e error no envelope cabem em 65.536
bytes (sondagem no validador). Erro de tamanho do envelope não torna por si só
snapshot.error uma falha de áudio. State events também passam pelo limite;
violação interna que impeça até fallback exige cleanup e saída 1, não JSON cortado.
`ok` de resposta significa que a operação foi atendida; `doctor.result.ok`
é a saúde do diagnóstico e pode ser false numa resposta `ok:true`.

Versão inválida com id válido: resposta v1 `E_PROTOCOL_VERSION` e sessão
continua. Método/params inválidos com id válido: `E_INVALID_ARGUMENT`.
JSON inválido, linha excedida, id inválido/duplicado ou envelope sem id seguro:
stderr e saída 2 após cleanup; **não inventar id/null** fora do wire v1.
Fila limitada; saturação responde `E_BUSY`, sem descartar resposta obrigatória.
Comandos são aplicados em ordem; snapshot confirma aplicação, não recepção.

Evento state: `{v:1,event:"state",seq:N,state:...}`. `seq` é crescente em
todos os eventos da mesma sessão (primeiro 1); lacunas são permitidas para
meter descartado. `revision` começa 0 e aumenta a cada mudança publicável
de snapshot, inclusive erro/warning; status sem mudança não aumenta.
Contadores param em 2^53-1; nunca dar wrap silencioso (reiniciar sessão
controladamente antes do limite). Eventos não contam como resposta de request.
Eventos state podem se intercalar com respostas; GUI ignora revisions antigas.

Meter é opcional e declarado em capabilities.events: no máximo 10 Hz,
`{v:1,event:"meter",seq:N,revision:N,input_dbfs:number|null,output_dbfs:number|null}`.
Valores em dBFS entre -100 e 0, silêncio em -100, sem leitura em null, sem
infinito; saída mede sinal enviado ao cabo. Coalescer/descartar meter antes
de bloquear áudio. Nunca descartar respostas de comandos.

`hello` informa protocol_version=1, app_version, engine_version (strings de
build, não prova de suporte), capabilities com todos os 13 métodos, eventos
suportados, processing_rate_hz=48000, frame_samples=480, channels=[1,2],
stdio=true e cross_session_control=false. Eventos state são obrigatórios.
GUI lê em worker, modifica Tk só por `after`; slider debounce 120 ms.
Timeout de hello 3 s e comando 5 s: erro visível, não sucesso otimista.
Timeout de cliente não desfaz comando: pedir status se pipe ainda saudável;
não repetir toggle automaticamente. Backend serializa comandos e limita espera.

## Snapshot, diagnóstico e erros

O schema enumera todos os campos obrigatórios e seus tipos. `available`
significa DLL/ABI válidas **e** captura/render realmente executando; só true
em `running`. `source_connected`/`output_connected` significam streams abertos,
não mera presença na enumeração. `enabled = available && effect_requested &&
intensity > 0`. OFF saudável: available=true, enabled=false, intensity=0.
Pedido de efeito mantém intensidade positiva durante waiting_device, mas
enabled=false. `idle`/`error` não mantêm streams. `waiting_device` pode manter
render emitindo silêncio; cabo ausente implica parar captura também.
Schema impõe explicitamente idle→effect_requested=false/intensity=0 e
output_connected=false→source_connected=false, inclusive durante reconexão.

`processing.channels` é 1 ou 2 (valor inicial 1 antes da seleção);
dry_delay_samples inicialmente **960, hipótese a validar**. Taxas de endpoint
são null antes de conhecidas; client_rate_hz sempre 48000. Metrics contam
desde start, zeram no próximo start; queued_ms mede FIFO processada,
clock_adjust_ppm o ajuste aplicado ao render. Métricas mudam em snapshots
publicados, não a cada amostra. Estado inicial tem métricas zero.

Erro: code enumerado no schema, message legível, retryable booleano e hresult
null ou string hexadecimal uppercase `0xXXXXXXXX` de 32 bits (não inteiro
assinado). retryable=true significa tentar de novo pode resolver sem mudar
o pedido; não autoriza reconexão infinita nem oculta erro. Erro do comando
fica no envelope; snapshot.error é só falha atual da sessão. Por exemplo,
troca de mic inválida pode falhar mantendo snapshot saudável e error=null.

Warnings são `{code,message}`: E_CONFIG_INVALID, E_CONFIG_WRITE_FAILED,
NOT_TESTED, W_FEEDBACK_EXTERNAL, W_MMCSS_UNAVAILABLE e W_AUDIO_DISCONTINUITY.
Não usar string solta, stack trace ou segredo. São avisos, não provas de teste.
doctor retorna `{ok,checks:[{name,severity,ok,code,detail}],state}`. severity é
info/warning/error; code=OK implica ok=true/info; NOT_TESTED implica
ok=false/warning. doctor.ok é false se existe check error com ok=false;
warnings não fazem saúde falhar, mas continuam explícitos.
Verificar OS/arquitetura, DLL/exports/frame/modelo, dependências, config,
endpoints/canais e streams se já ativos. **doctor não abre captura/render**:
permissão, formato negociado e áudio não exercitados ficam NOT_TESTED, nunca OK.
Enumeração e leitura de metadados são permitidas sem streams.

One-shots `devices --json` e `doctor --json` imprimem diretamente o objeto
devices/doctor (sem envelope/id). `--version` imprime versão textual;
`self-test --json` testa DSP offline, sem abrir dispositivos (sua fixture de
teste não é método RPC e seu relatório não é wire v1). CLI interativa é
`serve --stdio`; **não há on/off one-shot que controle outra sessão**.
Exits: 0 sucesso/doctor sem check error, 3 dependência/áudio indisponível,
2 uso/valor/protocolo inválido, 1 falha interna. Doctor ausente cabo pode
produzir objeto completo com exit 3. Sessão stdio mantém-se após erro de
pedido; exits 0 em shutdown/EOF limpos, 1 fatal, 2 protocolo irrecuperável.

## Dispositivos, conversão e prevenção de feedback

Mic eCapture → WASAPI shared → float32 interleaved 48k → RNNoise → FIFO →
WASAPI shared → **CABLE Input (eRender)**. Consumidor usa **CABLE Output**.
Persistir IMMDevice.GetId opaco UTF-8, não índice/friendly name. Enumeração
retorna id/name/flow/active/channels/mix_rate_hz/container_id/blocked_reason;
listas podem mostrar entradas bloqueadas para explicar indisponibilidade.
blocked_reason=null indica elegível, não prova de permissão/abertura.

Render somente VB-CABLE confirmado; sem fallback ao alto-falante padrão.
Identificar por propriedades/container e pista de nome, não só substring.
Ambiguidade exige seleção explícita/`E_OUTPUT_UNVERIFIED`. Bloquear captura
CABLE Output, endpoints do container do cabo e monitores/loopbacks conhecidos
(`E_FEEDBACK_SOURCE`). Metadados não provam que todo endpoint é físico.
Nunca habilitar loopback/captura de áudio do sistema; nunca mudar padrão,
volume/mute global, formato global ou Listen to this device.
Feedback externo provocado por outros apps é risco residual, não há AEC.

GetMixFormat/channel mask define canais; WAVEFORMATEXTENSIBLE float32 cliente
48k com AUTOCONVERTPCM|SRC_DEFAULT_QUALITY. Windows converte taxa do endpoint
(44,1/96k inclusive) para/de 48k; reportar taxa mix e cliente separadamente.
Falha de conversão/Initialize: E_FORMAT_UNSUPPORTED, sem exclusive/falsa taxa.
Mono usa um estado RNNoise e replica em render estéreo. Estéreo preserva L/R,
dois estados independentes. Estéreo→render mono ou >2 canais: erro explícito;
sem downmix implícito, descarte de canal ou resampling por perda de amostras.

Mic removido/permissão/reconfiguração: waiting_device, available/enabled=false,
erro específico; descartar áudio enfileirado e emitir silêncio no cabo restante.
Não mudar de mic automaticamente. Tentar somente IDs escolhidos em notificação
ou reconnect; retries em 1/2/4/8 segundos, intervalo máximo 8 s, sem busy-loop.
Cabo removido para captura também; nunca redirecionar voz a outra saída.
Troca de mic valida/abre novo antes de soltar anterior quando possível; falha
mantém anterior. Reconexão limpa DSP/dry/FIFO juntos, faz priming em silêncio.

## DSP, clocks e ownership de recursos

RNNoise v0.2, modelo padrão incorporado. ABI cdecl:
`rnnoise_get_frame_size()->int`, `rnnoise_create(NULL)->DenoiseState*`,
`rnnoise_process_frame(state,float out[480],const float in[480])->float`,
`rnnoise_destroy(state)->void`. Exigir frame_size=480 e estado não null.
Float normalizado ×32768 antes da rede, ÷32768 depois; verificar NaN/Inf;
saturar somente na fronteira de saída. Acumular pacotes arbitrários em 480
amostras por canal, não confundir frame temporal e quantidade interleaved.
Rede permanece aquecida no bypass. Mix: `(1-m)*dry_alinhado + m*wet`;
transição de m em rampa de 480 amostras sem reabrir streams.

**dry delay 960 é hipótese de implementação, não dado medido.** v0.2 tem
delayed_X/overlap-add; não copiar o dry corrente do LADSPA presumindo alinhamento.
Fixture real da DLL/correlação deve confirmar/corrigir delay antes de aceite.
480/48k=10 ms é tamanho de bloco; não latência total. Medir ponta a ponta.

Worker de áudio possui COM e todos os IAudioClient/capture/render na própria
thread, com a exceção controlada de chamada de clock descrita abaixo (ownership
e Release permanecem no proprietário); eventos captura/render/stop via WaitForMultipleObjects, EVENTCALLBACK,
SetEventHandle antes de Start. Principal lê JSON/enfileira; writer escoa
respostas/eventos; IMMNotificationClient só enfileira notificação. Sem disco,
JSON, alocação recorrente ou mutex da GUI no áudio. Pré-alocar buffers/estados.
Drenar captura com GetNextPacketSize, SILENT→zeros, sempre ReleaseBuffer;
render usa GetCurrentPadding e preenche somente espaço disponível.

FIFO processada: alvo inicial 20 ms/teto 100 ms, parâmetros de engenharia,
não SLA. Clocks independentes: RATEADJUST em render shared e
IAudioClockAdjustment.SetSampleRate; controlador por ocupação limitado a
±1000 ppm e slew ≤100 ppm/s. Alta ocupação aumenta consumo. Indisponibilidade
do ajuste: E_CLOCK_ADJUST_UNSUPPORTED, sem fila ilimitada. Underrun→zeros e
contador; overflow→descartar frames antigos de 480 até alvo e reiniciar estados
de alinhamento juntos, contar descontinuidade/avisar. Pressão persistente >5 s:
E_AUDIO_STALL, encerrar streams e exigir reconnect, não consumir CPU sem limite.
O estado lógico da sessão é preservado para reconnect. Priorizar render;
MMCSS Audio opcional, fallback com aviso, sem prioridade irrestrita.

### D04: controle de clock fora da thread de processamento realtime

**SetSampleRate nunca roda no worker de processamento**, mesmo se o registro
MMCSS falhar. Isso inclui taxa nominal inicial, correção periódica e reset.
Microsoft proíbe explicitamente chamar esse método na thread realtime; mover
só o cálculo de ppm não resolve. Não criar segundo IAudioClient para ajustar
outro stream: é a interface do mesmo render RATEADJUST que precisa ser usada.

Escolha mínima: uma thread de controle de clock por sessão, prioridade normal,
sem MMCSS, sem buffers WASAPI/DSP. Worker proprietário e controle chamam
CoInitializeEx(COINIT_MULTITHREADED), conferem sucesso (S_OK ou S_FALSE), e
equilibram cada sucesso com CoUninitialize. Todas essas threads pertencem ao
mesmo MTA do processo: COM permite chamada de interface entre threads desse
apartment sem marshal/proxy. Essa é a garantia exigida, não uma suposição de
ponteiro COM genérico thread-safe. RPC_E_CHANGED_MODE/qualquer falha aborta
startup; não aceitar STA, não ignorar HRESULT nem emprestar ponteiro entre
apartments diferentes. Não há caminho alternativo STA neste contrato.

O proprietário obtém IAudioClockAdjustment por GetService no render já
inicializado e retém sua referência. Controle recebe **empréstimo não proprietário**
somente após publicação sincronizada, e só chama SetSampleRate. Criação da
thread/handshake estabelece happens-before; o objeto/interface/IAudioClient
permanecem vivos até o término confirmado da thread. Controle não faz AddRef,
Release, GetService, Stop, Reset ou destruição do cliente. Release do serviço
original e de IAudioClient ocorre no mesmo worker proprietário, após join,
conforme requisito documentado de GetService. Sem ponteiro raw entregue à GUI,
RPC ou outra thread sem esse lifetime. Não liberar objeto enquanto chamada
estiver em voo. Ownership de capture/render/buffers e seus pares Get/Release
não muda; nenhum mutex de controle é adquirido pelo caminho de áudio.

Canal interno fixo e limitado (mailbox/filas SPSC com atomics acquire/release,
sem data race em struct compartilhada) transporta `{generation,serial,ppm}`.
Thread de áudio calcula ocupação/controlador e publica alvo no máximo a cada
50 ms, sem esperar aplicação, sem alocação ou join; pode coalescer alvos ainda
não consumidos. Controle aplica apenas o último alvo elegível da geração ativa,
mantendo ±1000 ppm e slew ≤100 ppm/s pelo tempo real decorrido desde último
sucesso, não pelo número de mensagens. Apenas uma chamada em voo. Resposta
interna fixa `{generation,serial,applied_ppm,hresult}`; telemetria pública
clock_adjust_ppm só avança após sucesso confirmado, não quando pedido é posto.
Canal de falha/stop não pode ser perdido se fila cheia; erro latched/atômico e
evento de wake independente. Nenhuma mudança no wire JSON/capabilities.

Startup e reset ocorrem em fase de lifecycle **fora da seção MMCSS/packet loop**:
controle confirma taxa nominal 48000 antes de Start, deadline de handshake
500 ms, abortável por quit. Só depois iniciar streams/observar callbacks e
anunciar available. Falha de COM/GetService/SetSampleRate retorna
E_CLOCK_ADJUST_UNSUPPORTED com HRESULT quando aplicável; prazo vencido retorna
E_TIMEOUT, não sucesso/bypass. Em reset: pausar ambos streams e devolver buffers,
invalidar geração anterior, aguardar fim da chamada antiga no lifecycle, limpar
DSP/FIFO/controlador, confirmar nominal para nova geração e só então retomar.
Não permitir aplicação tardia de alvo antigo depois de confirmar a nova geração.
Não enviar reset síncrono e esperar em GetBuffer/process/render/tick realtime.

Teardown (stop, EOF, shutdown, perda de dispositivo ou falha): invalidar geração,
sinalizar stop do controle e **parar captura/render imediatamente no proprietário**,
sem depender do retorno de SetSampleRate; sair da seção MMCSS e depois aguardar
término do controle por até 500 ms no lifecycle. Quit tem precedência sobre
novos alvos; controle não inicia outra chamada depois de observar stop. Após
join, liberar serviço, clientes, demais recursos e COM no proprietário.
Sem TerminateThread, detach com referência pendurada, Release concorrente ou
join infinito no worker realtime. Chamada COM em voo não tem cancelamento
garantido por esta API: prazo vencido é falha fatal, **não** licença para liberar
objetos em uso. Manter owner/referências vivos, sinalizar fatal ao supervisor e
encerrar o próprio processo pelo mecanismo de falha/Job já previsto dentro dos
prazos existentes (motor 2 s/GUI 3 s); não anunciar cleanup COM concluído nesse
caminho. SO recupera recursos do processo terminado. CLI stdio também exige
supervisão fatal de prazo, não pode depender exclusivamente da GUI para sair.

Gates específicos D04: com interface fake/instrumentada, verificar thread ID
distinto/ausência de MMCSS em todas as chamadas (nominal/tick/reset), e mesmas
thread IDs de GetService/Release serviço/Release cliente; COM init falhando
impede uso do ponteiro. Testar targets coalescidos, limites/slew, applied versus
requested, gerações obsoletas, erro HRESULT, controle atrasado/bloqueado e stop
durante chamada: áudio para sem aguardar ack, não há use-after-free/double
Release e watchdog sai no prazo sem falso sucesso. Verificar source-level que
não resta SetSampleRate no packet loop; teste fake não prova comportamento COM.
No Windows real: validar compartilhamento no mesmo MTA, taxas suportadas,
reset/reconexão, DLL real, drift sob carga e stop/EOF durante ajuste por ≥30 min,
sem dropouts/locks/órfãos. Estes gates não foram executados nesta especificação.

Fontes oficiais (fundamentação, não testes):
- [SetSampleRate: proibição realtime e shared mode](https://learn.microsoft.com/en-us/windows/win32/api/audioclient/nf-audioclient-iaudioclockadjustment-setsamplerate).
- [GetService: liberar serviço na thread que libera IAudioClient](https://learn.microsoft.com/en-us/windows/win32/api/audioclient/nf-audioclient-iaudioclient-getservice).
- [COM MTA: mesmo apartment, sem marshalling entre suas threads](https://learn.microsoft.com/en-us/windows/win32/com/multithreaded-apartments).

Config única do motor: `%LOCALAPPDATA%\nvclean\config.json`, schema_version=1,
mic_id/output_id nullable e last_positive_intensity (0,1], padrão 1. tmp+replace;
somente motor grava, após validação/aplicação; GUI não grava cópia. Nunca áudio
nem ON em disco. Config inválida: defaults em memória + warning, preservar
arquivo original; falha de escrita avisa e não finge preferência salva.

Mutex por SID/usuário impede motores de áudio ativos duplicados (`E_BUSY`);
não matar outro motor. GUI associa filho a Job Object KILL_ON_JOB_CLOSE antes
de enviar start; falha de associação impede start. Fechar envia shutdown;
worker acorda, Stop/Reset, Release COM/buffers/eventos/RNNoise, join e exit
(alvo 2 s). GUI espera 3 s, termina só seu job se necessário e mostra falha.
EOF cancela áudio imediatamente. Nenhum serviço, processo neto ou órfão.

Writer usa I/O cancelável (overlapped ou thread dedicada cujo WriteFile síncrono
possa ser cancelado com CancelSynchronousIo). Prazo absoluto máximo **1 s por
linha desde o início da tentativa**, não renovado por progresso parcial;
fila de saída limitada a 16 linhas/1 MiB e nunca aguardada pelo worker de áudio.
Esse limite inclui a linha em escrita; respostas não podem ser descartadas
silenciosamente. Pipe quebrado,
prazo vencido ou overflow irrecuperável da fila obrigatória: sinalizar parada
imediata do áudio, cancelar I/O pendente, limpar recursos e sair 1; meter pode
ser descartado antes disso. Nunca esperar o leitor indefinidamente.
Em shutdown/EOF, cleanup de áudio é prioritário e não depende de flush:
resposta shutdown só é tentada se o canal ainda estiver saudável, sujeita ao
mesmo prazo (inclusive um write anterior já em curso). Em EOF não se acrescenta
resposta. Cancelar writer bloqueado e join com prazo, respeitando os 2 s de
saída do motor e 3 s de proteção do Job Object. Uma escrita parcial seguida
de cancelamento torna o canal inutilizável: fechar, não concatenar fallback
na linha parcial nem alegar entrega. Em stdout saturado, encerramento limpo
de áudio pode ocorrer sem a resposta chegar; diagnóstico stderr é best effort,
também não pode impedir cleanup. GUI trata EOF/falha do filho, não sucesso.

## Build, instalação e gates de aceite

Entry points: `nvclean-engine.exe` nativo e `nvclean-app.exe` Python sem console.
CMake engine aceita RNNOISE_ROOT, NLOHMANN_JSON_INCLUDE_DIR, NVCLEAN_VERSION;
target nvclean-engine e CTest offline. nlohmann/json header-only v3.11.3,
travado por hash, sem download implícito do CMake. RNNoise via MSYS2 UCRT64/
Autotools, v0.2 commit `904a876dce1f9ab8860c0a5000ed151f9f6eef58`, sem AVX
obrigatório. Modelo rnnoise_data-0b50c45.tar.gz exige SHA256 verificado antes
de extrair; tag sozinha não basta. CPython 3.12 x64 e PyInstaller onedir;
patch/versão exatos e hashes são responsabilidade do lock DevOps, não testes
já realizados. Incluir Tcl/Tk, não exigir Python no destino.

Staging `build/windows/stage/`: nvclean-engine.exe, nvclean-app.exe,
`native/rnnoise.dll`, `native/` DLLs transitivas UCRT64 auditadas, `_internal/`
runtime Python/Tcl/Tk, `licenses/`, `SOURCE/`. Engine carrega RNNoise
dinamicamente por caminho absoluto de instalação com LoadLibraryExW/busca
restrita a native e System32, não PATH/cwd. Verificar exports/ABI; sem modelo
ou DLL arbitrário em argumentos. O nome da cópia rnnoise.dll não muda ABI.

`powershell -File packaging/windows/build.ps1 -Version <versão>` gera
`dist/nvclean-<versão>-windows-x64-setup.exe` e
`dist/nvclean-<versão>-windows-x64-source.zip`. Um instalador Inno EXE, não MSI
nem promessa de exe monolítico. Instala por usuário em
`%LOCALAPPDATA%\Programs\nvclean`, sem admin/autostart/driver; abrir no final só
por opção explícita. Uninstall remove só instalação, preserva config e driver.
Artefatos incluem licenças completas/fontes correspondentes GPL e dependências.
Workflow Windows build/test/upload-artifact com contents:read, sem Release/tag;
não ampliar publicação Linux existente. Aviso SmartScreen/antivírus sem
assinatura é risco a comunicar, não defeito automaticamente resolvido.

Gates automatizáveis: wire/params/limites/revisions, transições e persistência,
seleção segura/desconexão simulada, packets 1/127/441/480/512/1024, mono/L-R,
escala/NaN/bypass/alinhamento, fixture real DSP offline, clocks ±500 ppm por
30 min simulados, under/overflow, GUI fake/timeout e cleanup. Windows CI:
incluir stdout saturado/leitor parado, shutdown/EOF durante write bloqueado,
pipe quebrado/escrita parcial; áudio deve parar antes de qualquer flush e o
processo sair dentro do prazo, sem resposta falsamente marcada entregue.
Sondagens de contrato cobrem estados inválidos idle ON/captura sem render,
devices >65.536 bytes sem truncamento, fallback completo com mesmo id e
snapshot máximo com Unicode/escapes (verificador local não executa o motor).
build/exports/depends/version/self-test real DLL, doctor cabo ausente com exit 3
esperado (não `|| true`), GUI/Tcl inicial sem áudio, install/uninstall e órfãos.

**Windows real obrigatório:** mic+VB-CABLE+app consumidor, mono/estéreo,
44,1/48/96k quando disponíveis, ON/OFF/0/0.6/restauração sem derrubar chamada,
troca/desconexão/permissão/ocupado/suspend-resume, fechar/matar GUI, ≥30 min
sob carga para medir clocks/latência/dropouts, defaults/volumes/saída intactos.
Schema válido, build e CI sem hardware não equivalem a Windows funcional.

## Exemplos e validação local

`examples/valid.ndjson` é corpus de exemplos fictícios independentes, não
transcrição de uma sessão nem identificação real de dispositivos. As respostas
representativas não cobrem todos os IDs solicitados. `invalid.ndjson` contém
casos inválidos, inclusive uma linha de JSON malformado, com motivos em
`invalid-reasons.json`. Não enviar esses exemplos ao motor com áudio real.
`invalid-states.ndjson` contém regressões D-01: linha 1 idle com pedido ON/mix
positivo; linha 2 waiting_device capturando apesar de render desconectado.

`python3 windows/contracts/validate_examples.py` verifica sintaxe, refs locais,
keywords usadas neste schema e exemplos positivos/negativos sem dependências;
é um verificador limitado ao subconjunto usado aqui, **não** implementação
completa de JSON Schema nem revisão independente. Com jsonschema já instalado,
também compara resultados com Draft202012Validator/check_schema. Não instala
pacotes, abre áudio, cria cache ou escreve arquivos. Regras entre mensagens,
limite de bytes/chaves duplicadas e monotonicidade também exigem testes do motor.
