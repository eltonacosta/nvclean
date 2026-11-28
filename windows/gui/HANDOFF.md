# Entrega para integração/revisão/QA

Implementação **local**, exclusiva de `windows/gui/**`, a partir de
`67f4844964b46fe494b60bf731096ef5b3ab5dcc`. Branch `feat/windows-frontend`.
Contrato lido: `windows/contracts` do clone do Arquiteto, commit
`f07ee905b7ced678000ee894dfbf574481cc2fdb`, mais esclarecimentos do Coordenador
sobre idle e captura sem destino. Somente cliente/GUI foi alterado; nem contrato,
motor, Linux ou packaging.

## Arquivos

- `main.py`: entrada, UI ttk, controller e smoke Tk+motor real sem captura.
- `protocol.py`: codec/validação wire v1, deadlines, revisões, snapshot único.
- `transport.py`: pipes assíncronos e ciclo de vida do filho/job.
- `job.py`: ctypes Win32 Job Object KILL_ON_JOB_CLOSE.
- `viewmodel.py`: seleção explícita e controles derivados do estado confirmado.
- `__init__.py`, `tests/**`: testes unittest/fake sem display ou APIs de áudio.
- `README.md`: uso, empacotamento/smoke e limitações.

## Evidência local

- `python3 -B -m unittest discover -s windows/gui/tests -v`: 45 testes OK,
  inclusive prazo real de 3 s e encerramento forçado do fake travado sem threads leitor/writer restantes.
- Cliente validou os 22 exemplos válidos independentes do contrato acima,
  associando IDs aos métodos correspondentes; não são sessão real/áudio.
- `git diff --check`: sem erros. Fontes compilados em memória sem cache.
- Host Python 3.12.3/Linux aarch64 sem tkinter/Ruff/Flake8; nenhuma instalação.
- Subprocessos usados: apenas fake Python inspecionado, sem áudio; Job fake
  injetado nos testes. Casos EOF/linha excedida/parcial/filho travado/recusa de
  atribuição e encerramento são testados. API Job real continua não exercitada.

## Gates pendentes (não aprovação)

Correção QA-01: strings e chaves JSON recebidas/emitidas rejeitam surrogates
isolados como ProtocolError antes de aplicar estado/serializar. Erro de
codificação também é convertido; controller invalida o estado e encerra só o
filho. Emojis UTF-8 e pares JSON válidos continuam aceitos. Seis regressões
permanentes cobrem codec/receive/serialize/chaves/controller/positivos.
Reexecutados 23 testes de GUI do `test_independent.py` do QA contra módulos
deste checkout: todos OK, incluindo os três casos originais QA-01. Os quatro
testes de packaging/runtime/schema foram excluídos por serem de outros donos.
Essa reexecução pelo autor não substitui o reteste independente do QA.

1. Integrar engine/contrato/packaging e executar unittest novamente.
2. Windows x64: build PyInstaller, smoke real no pacote e após instalar,
   verificação real de Job Object/cleanup sem órfãos.
3. QA gráfico real: teclado, Narrator/leitor de tela, alto contraste, DPI
   100/150/200%, nomes longos, resize e mensagens. Os mocks não comprovam isso.
4. Windows com hardware e VB-CABLE: todos os fluxos de captura/filtro/troca/
   desconexão/reconexão/fechamento e ≥30 min sob carga. Não houve gravação nem
   captura real; **não declarar Windows funcional** com esta entrega.

Não houve push/PR/deploy/download/serviço. Clone e fontes permanecem no
workspace do Frontend. Temporários de teste são removidos; nenhum worker/filho
de teste deve permanecer. Não foram encontrados caches `__pycache__` na árvore;
rodadas finais usam `-B` também no filho para evitar criá-los.
