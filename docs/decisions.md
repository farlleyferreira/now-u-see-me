# Decisões tomadas pelo assistente (log)

Formato: data · decisão · motivo · onde se aplica. O operador pode reverter qualquer uma.

- 2026-12-26 · As 5 demandas reais da v0.1 são conduzidas pelo assistente como operador **por procuração**, marcado no banco e no relatório · operador pediu dependência zero · design §16.
- 2026-12-26 · Fase 0 em perfil descartável `nusm-phase0` · não alterar a configuração do perfil default · `docs/phase0-report.md`.
- 2026-12-26 · Adaptador Hermes roda cada agente em perfil próprio e enxuto (toolsets mínimos, `--ignore-rules`) · overhead fixo medido de ~26,6k → 6,4k tokens por chamada · design §12, §14.
- 2026-12-26 · Leitura de cota no Hermes tratada como "degradado" · sem API programática de saldo; aplica a regra de "limite desconhecido" do design §13.
