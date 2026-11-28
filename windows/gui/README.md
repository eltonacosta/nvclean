# GUI Windows — implementação local, não validação de áudio

Interface separada em Python 3.12 `tkinter/ttk`, apenas biblioteca padrão.
Alvo inicial Windows 11 x64; Linux/GTK não foi alterado. Não existe bandeja,
autostart, serviço, porta, driver nem persistência pela GUI. Somente o motor
grava configuração. Os nomes/IDs das fixtures são **dados fictícios**.

## Entrada e empacotamento

- Entry point: `windows/gui/main.py`; também aceita `python -m windows.gui.main`.
- Em fonte: `python windows/gui/main.py --engine C:\caminho\absoluto\nvclean-engine.exe`.
  Sem esse argumento, resolve somente `<checkout>/windows/build/Release/nvclean-engine.exe`.
- Em pacote: `nvclean-app.exe` resolve somente seu irmão `nvclean-engine.exe`,
  com caminho absoluto. Não consulta PATH/cwd/variável de ambiente.
  `--engine` é recusado quando congelado pelo PyInstaller.
- O motor é aberto como `[caminho_absoluto, "serve", "--stdio"]`, `shell=False`.
  Um Job Object com `KILL_ON_JOB_CLOSE` deve ser criado e receber o filho **antes
  de qualquer comando**. Recusa do Job impede handshake/captura. O mutex por SID
  continua sendo responsabilidade do motor; nenhum processo externo é encerrado.
- DevOps deve congelar com PyInstaller **onedir**, nome `nvclean-app`, sem
  console, coletando Tcl/Tk e módulos irmãos. A importação condicional suporta
  o entry point como script e pacote; não é necessário pacote PyPI para a GUI.
  Empacotar o resultado com `nvclean-engine.exe` ao lado e dependências/licenças
  nativas conforme contrato. Este diretório não implementa o instalador.
- Testes de pacote devem aguardar o exit do executável, inclusive no Windows:
  `nvclean-app.exe --smoke-test`, saída **0 sucesso / 1 falha**. O executável
  sem console pode não exibir stdout; o exit code é o resultado verificável.

## Smoke real, sem captura

`--smoke-test` usa exatamente o resolver normal, cria Tk real, consulta versões
Tcl e Tk, inicia motor real isolado no Job, envia somente `hello` e `shutdown`,
valida o contrato e snapshot final, aguarda até 3 segundos pelo filho, destrói
Tk. Falha se Tk/motor/handshake/cleanup não funcionar ou exigir kill.
Não usa fake, não envia `start/on`, não pede permissão nem abre streams. Rodar
no artefato congelado **e após instalar**. Não substitui teste com mic/VB-CABLE.

## Fluxo e apresentação

Controles nativos ttk respeitam tema/foco/alto contraste Windows (a verificar
em máquina real), sem paleta própria ou redesenho do GTK. Título Segoe UI 22,
corpo nativo do sistema; alinhamento esquerdo e uma coluna redimensionável.
Rota explícita no topo, dispositivos no meio, estado confirmado e diagnóstico
abaixo. Nenhuma animação ou indicador de nível inventado. Texto nunca depende
somente de cor. Este é um arranjo funcional conservador; não há direção visual
adicional aprovada nem alegação de inspeção gráfica.

- Não seleciona automaticamente sequer um dispositivo único. Mostra bloqueados
  com motivo e ausência/ambiguidade de destino. Identidade/segurança real do cabo
  é do motor; o cliente ainda bloqueia nomes manifestamente errados.
- Iniciar é distinto de Ligar filtro e Parar. Start confirmado começa bypass.
- Troca de mic exige escolher e clicar **Aplicar microfone escolhido**; destino
  só muda após parar. Estado lista também origem/destino efetivamente confirmados.
- ON/OFF/intensidade em `waiting_device` alteram o pedido, sem anunciar efeito
  ativo; reconectar usa IDs do motor, sem fallback a alto-falantes/outro mic.
- Slider 120 ms de debounce; percentual solicitado não é sucesso. A confirmação
  vem do snapshot, inclusive último mix positivo restaurado por ON no motor.
- Diagnóstico apresenta cada check, seus códigos e NOT_TESTED explicitamente.
- Tab/Shift+Tab e controles nativos; Alt+M origem, Alt+D destino, Alt+I intensidade;
  intensidade também usa setas/Home/End. Diagnóstico é texto selecionável e rolável.
- Timeout hello 3 s, comando 5 s. Um timeout de comando torna o estado incerto,
  desabilita controles e pede `status` se pipe não falhou; nunca repete toggle.
  Falha na reconfirmação, JSON inválido, saturação, EOF ou falha de I/O invalida
  estado e encerra só o filho/job próprio. Filas e linhas são limitadas.
- Leitura/escrita/espera ficam em workers; somente a thread principal usa Tk
  e consome a fila via `after`. Escrita parcial é tratada, sem bloquear a UI.
- Fechar envia shutdown, espera 3 s em worker, mata só o filho/job se necessário;
  fechamento forçado mostra erro. Janela continua responsiva até confirmar cleanup.

## Testes locais

Na raiz do checkout:

```sh
python3 -B -m unittest discover -s windows/gui/tests -v
git diff --check
```

`unittest` cobre codec UTF-8/limite 65.536 bytes antes de LF/duplicatas/NaN,
IDs/métodos/params, handshake/capabilities, versões, snapshots/revisões/eventos,
Unicode escalar em strings/chaves (isolados rejeitados; emoji/par JSON válido aceitos),
timeout/reconfirmação, seleção explícita/bloqueada, ausência de sucesso otimista,
debounce e shutdown. Transporte usa pipes e subprocesso Python real **falso e
inspecionado**, sem áudio, com Job de teste. Isso não testa a API Job no Windows.
`tests/test_controller.py` usa objetos falsos, não cria Tk nem afirma teste gráfico.

Sem lint/build de GUI definidos na base; GUI não tem dependências de lint próprias.
O empacotamento pertence ao DevOps. Aqui **não foram validados** Windows real,
Job Object real, integração com engine C++, EXE/PyInstaller, instalação, smoke
de pacote, leitor de tela, alto contraste, teclado gráfico, escalas DPI ou áudio.
O host é Linux ARM64; esses gates devem ocorrer em CI Windows e hardware real.
O Python 3.12.3 local não inclui `tkinter`; portanto não houve criação de
janela/Tcl/Tk neste host, mesmo existindo DISPLAY. Ruff/Flake8 não estão
instalados; não foram instaladas ferramentas. `git diff --check` e compilação
em memória de todos os fontes são checagens estáticas, não build de EXE.

Testes usam temporários isolados removidos automaticamente; `-B` evita novos
caches (subprocessos fake também recebem `-B`). Não existem downloads, serviços
ou processos permanentes nesta GUI/testes. O clone local e seus fontes permanecem.
