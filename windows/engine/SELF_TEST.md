# Relatório estável self-test v1 (offline, DLL real)

`nvclean-engine.exe self-test --json` não inicializa COM/áudio/dispositivos.
Não usa o fake de testes unitários. Executa a DLL instalada em native/rnnoise.dll,
confere origem com GetModuleFileName+equivalent e retorna SHA256 do arquivo dessa
origem (CNG/BCrypt). CI deve comparar com hash da DLL esperada do staging.
Isto é rastreabilidade de execução do código revisado, não atestação criptográfica
de um executável malicioso capaz de falsificar JSON.

## Shape de sucesso

- `report_version:1`, `kind:"rnnoise-real-offline"`, `engine_version:string`,
  `ok:true`, `audio_captured:false`, `hash_encoding:string`.
- `dll:{loaded:true,path:absolute,sha256:lowercase64hex,abi:"cdecl",
  model:"builtin-default",exports:["rnnoise_get_frame_size","rnnoise_create",
  "rnnoise_process_frame","rnnoise_destroy"]}`.
- `processing:{rate_hz:48000,frame_samples:480,channels:[1,2],dry_delay_samples:N}`.
- `alignment:{measured:true,delay_samples:N,correlation:number,search_max_samples:1920,
  fixture_id:"voiced-marker-v2",reference_filter:"rnnoise-v0.2-highpass",
  distant_correlation:number,distant_margin:number,adjacent_margin:number,
  peak_exclusion_samples:8}`.
- `tests`: exatamente5 objetos, nomes únicos abaixo.

| Teste | samples (frames temporais) | channels/output_channels | Verificação |
|---|---:|---|---|
| alignment-real |38400|1/1|Modelo DLL real, voiced-marker-v2 sintético, correlação>=0.65, margem pico distante>=0.05 fora±8samples, margem vizinho>=0.0001; busca0..1920, não960 presumido|
| bypass-mono-replica |15360|1/2|Comparação amostra a amostra dry normalizado atrasado e réplica L/R; DLL permanece aquecida|
| bypass-stereo |15360|2/2|Dry atrasado L/R independente|
| wet-scale-mono |15360|1/2|Resultado após rampa480 contra chamadas reais diretas em outro estado DLL, *32768 /32768 e clip|
| wet-scale-stereo |15360|2/2|Mesma comparação com2 estados referência independentes|

Cada teste contém `name,passed,samples,channels,output_channels,input_sha256,
output_sha256,finite,peak,rms,detail`. Exceto alignment-real, contém também
`reference_sha256,max_abs_error,tolerance:0.000001`. Hashes de fixture são IEEE754
float32 little-endian interleaved; alignment-real usa escala PCM interna RNNoise,
demais usam float normalizado. Peak/rms são saída medida; alignment pode superar1
por estar em PCM. Demais peak<=1 e RMS>1e-7 obrigatórios. Todos finitos e passados,
comparação<=1e-6; só então ok agregado=true/exit0. Hashes numéricos podem variar
entre toolchains/CPU/modelos; CI não deve fixar hashes de floats por plataforma.

## Falha

Shape de topo permanece: `ok:false`, `audio_captured:false`, `tests:[]` ou testes
já executados, `processing.dry_delay_samples:null` e alignment não medido se falhar
antes da calibração; `error:{code,message,retryable,hresult}`. DLL ausente:
`dll:{loaded:false}`, `E_DLL_MISSING`, exit3. DLL/ABI/fixture inválida também exit3.
Falha interna/hasher exit1. Não transformar ausência da DLL em sucesso fake.

## Gate fornecido ao DevOps

Após obter exit0 do processo (sem ignorar returncode), validar o arquivo completo:

```powershell
python -B windows/engine/tests/validate_self_test_report.py self-test.json build/windows/stage/native/rnnoise.dll
```

O validador rejeita `{ok:true}`, campos ausentes, DLL não carregada/hash/origem
diferentes, fixture omitida/falha/silêncio, não finitos, escala/alinhamento errados.
Ele apenas valida relatório; não executa áudio ou DLL por conta própria.
`test_self_test_report.py` usa explicitamente dados fictícios para testar o gate,
nunca evidência de execução RNNoise. Estes unitários podem rodar no Linux.

Este relatório **não** comprova microfone/WASAPI/CABLE/latência/Windows funcional.
O doctor continua objeto completo do contrato f07ee90 com checks/state e NOT_TESTED
para áudio/permissões não exercitados.

## Correção da fixture após CI real

O ruído filtrado v1 era removido pelo denoiser e a diferença para o pico vizinho
era um critério incorreto de ambiguidade: picos de correlação de sinal limitado
em banda são suaves. v2 usa12 harmônicos com pitch173±19Hz modulado1.7Hz,
envelope0.6+0.3sin(3.1Hz), amplitude10000PCM e marcador broadband xorshift32
seed0x94d3a7b1/amplitude4000. Sem voz gravada/download de áudio. Referência de
correlação passa pelo high-pass v0.2 de coeficientes fixados {-2,1}/
{-1.99599,0.99600} para não confundir fase do filtro com atraso. Entrada enviada
ao RNNoise permanece fixture original, não referência filtrada.

O melhor lag é buscado em TODAS1921 posições; separação distante evita aliases
de pitch, separação vizinha exige máximo único. Limiar é gate de identificação
desta fixture, não métrica universal de qualidade. Falha fraca/ambígua/silenciosa
continua E_RNNOISE_ABI, nunca bypass/sucesso. Campos novos são aditivos em
report_version1; gate agora exige fixture_id v2 e suas margens. Empacotamento deve
usar o validador desta revisão, não aceitar relatório antigo sem evidência.

Probe opcional Linux `nvclean-rnnoise-offline-probe <absolute-librnnoise.so>` executa
a mesma calibração de produção e comparações DSP reais mono/stereo offline. Não
é self-test Windows nem carrega DLL Windows; serve para reproduzir/verificar DSP
no host disponível, sem capturar áudio. Ver medidas e fontes em VALIDATION.md.
