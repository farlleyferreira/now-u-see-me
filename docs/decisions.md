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

## 2026-12-27 — Overhead de execução (#9, Task 10)
- **Hook continua um processo Python por evento** (`hook_command` chama o launcher a cada evento). Um daemon de hook persistente foi adiado: exige suporte do runtime Hermes (não existe na v0.x e não foi implementado aqui). Fica como trabalho futuro quando o Hermes expor um hook de processo longo ou socket.
- **`CHEAP_ROLES` confirmado em uso**: `model_for()` aplica `CHEAP={'anthropic': 'claude-haiku-4-5'}` a `scout-agent`, `planner-agent` e `data-agent`, e `STRONG={'anthropic': 'claude-sonnet-4-6'}` aos demais seis papéis; `run_agent()` acrescenta `-m <modelo>` somente quando há mapeamento para o provedor. Provedores de fallback (`openai-codex`, `nous`) não têm mapeamento de modelo configurado e usam o modelo padrão do provedor (sem `-m`). Coberto por testes em `tests/test_profiles.py` e `tests/test_hermes_adapter.py`.
- **Orçamento explícito de chamadas de ferramenta por papel e complexidade** adicionado ao SOUL de todos os nove agentes (`LEAN_CALLS` + `lean_budget_block()` em `src/nowuseeme/profiles/__init__.py`, antes do bloco caveman): em demandas da trilha lean, máximo N chamadas por execução conforme complexidade baixa/média/alta; teto absoluto = coluna alta; ao atingir o limite, parar e entregar resultado com evidência. Tabela `(baixa, média, alta)`: product (8,12,16), scout (5,8,12), architect (8,12,16), planner (5,8,12), developer (12,20,30), security (6,10,14), qa (8,12,18), manager (5,8,12), data (5,8,12). Perfis Hermes live `nusm-*/SOUL.md` regerados a partir deste worktree (fora do repo).
- **Teto rígido** permanece `hermes --max-turns 80` em `run_agent()` por enquanto; o orçamento do SOUL é instrução ao agente e não substitui esse limite do runtime.
- **Paralelização de tasks independentes não implementada na v0.x**: os cards continuam executados em sequência (um `run-agent` por vez no fluxo do host/board); execução paralela em janelas simultâneas fica documentada como trabalho futuro.
- **Medição real disponível**: probe de inicialização do launcher (`python <launcher> --version`, 5 execuções): 0,182 / 0,202 / 0,147 / 0,151 / 0,158 s, mediana 0,158 s. Nenhum benchmark ao vivo de LLM ou de hooks foi executado nesta task; os tempos de modelo/overhead do teste dos 5 sites (9,3 min / 5,7 min) permanecem a linha de base.

## 2026-12-29 — v1.0.0: release só no GitHub, sem PyPI (decisão do operador)
A tag `v1.0.0` publica sdist e wheel como anexos do GitHub Release; o job de PyPI foi removido de
`.github/workflows/release.yml` e não deve voltar sem pedido do operador. A primeira tentativa de release falhou só
por falta de Trusted Publisher no PyPI, nada foi publicado lá (`invalid-publisher`).

## 2026-12-26 — Publication deferred to v1.0 (operator decision)
GitHub and PyPI publication is skipped for v0.1 and v0.x. The kit is published only when the whole v1.0 runs end to
end (full parity matrix, doctor green, capability script passing on the three runtimes). Until then: local commits only.
