# Decisões tomadas pelo assistente (log)

Formato: data · decisão · motivo · onde se aplica. O operador pode reverter qualquer uma.

- 2026-12-26 · As 5 demandas reais da v0.1 são conduzidas pelo assistente como operador **por procuração**, marcado no banco e no relatório · operador pediu dependência zero · design §16.
- 2026-12-26 · Fase 0 em perfil descartável `nusm-phase0` · não alterar a configuração do perfil default · `docs/phase0-report.md`.
- 2026-12-26 · Adaptador Hermes roda cada agente em perfil próprio e enxuto (toolsets mínimos, `--ignore-rules`) · overhead fixo medido de ~26,6k → 6,4k tokens por chamada · design §12, §14.
- 2026-12-26 · Leitura de cota no Hermes tratada como "degradado" · sem API programática de saldo; aplica a regra de "limite desconhecido" do design §13.
- 2026-12-26 · No Hermes, o operador usa o perfil dedicado `nowuseeme` (`hermes -p nowuseeme`, depois `/now-u-see-me`) · os hooks registram toda mensagem do operador naquele perfil; instalar no perfil default capturaria conversas que não são do kit · design §14.1.
- 2026-12-26 · Identidade do agente nos hooks vem do cabeçalho do primeiro prompt (`demand_id/card_id/project_root/your_name`), gravada na tabela `sessions` · o Hermes entrega aos hooks um ambiente filtrado (sem NUSM_AGENT) · `hook.py`.
- 2026-12-26 · Rodada agendada `nowuseeme-autonomo` mantida pausada · uma rodada paralela interferiu no ambiente (banco temporário); trabalho segue nesta sessão.
- 2026-12-26 · Dados de teste de fumaça apagados do banco real antes do uso (eram artefatos do assistente, não dados do operador).

## 2026-12-26 — Publication deferred to v1.0 (operator decision)
GitHub and PyPI publication is skipped for v0.1 and v0.x. The kit is published only when the whole v1.0 runs end to
end (full parity matrix, doctor green, capability script passing on the three runtimes). Until then: local commits only.
