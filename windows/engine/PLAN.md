# Motor Windows — plano e verificação

- [x] Conferir base, instruções, isolamento e contrato v1.
- [x] Implementar domínio, protocolo, persistência e DSP testáveis sem áudio.
- [x] Implementar DLL restrita, enumeração e worker WASAPI/COM.
- [x] Executar checagens disponíveis e registrar limites reais.
- [x] Preparar commit local e entrega para integração/revisão/QA.
- [x] Correções revisão D01/D02/R01/D03/D04 e QA04 implementadas; testes fake/Linux e cross-build, revisão/Windows real pendentes.
- [x] Falhas CI: fixture voiced-marker-v2 verificada com RNNoise v0.2 real Linux offline e cleanup Win32 tolerante; reteste Windows no CI pendente.

Somente `windows/engine/**` pertence a esta entrega. Windows 11 x64 é alvo
inicial de build, não suporte ou áudio comprovados. Não capturar áudio neste host.
