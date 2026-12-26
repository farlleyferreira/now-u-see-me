# Fase 0 — Relatório de capacidades do Hermes

> Data: 2026-12-26 · Hermes Agent v0.23.0 (Windows 11) · Perfil descartável `nusm-phase0` (clonado do default; a configuração do default não foi tocada).
> Artefatos: `spikes/phase0/` (`mcp_probe.py`, `hook_probe.py`, `run_full_probe.py`, `probe_push_block.py`).

## Matriz de capacidades

| Capacidade (design §14.2) | Estado | Evidência |
|---|---|---|
| **Execução sem tela** | suportado | `hermes -p <perfil> chat -Q -q "<prompt>" --provider <p> -m <modelo> --source tool --accept-hooks` responde e sai (~5 s para uma resposta curta). Também existem `--format stream-json`, `--max-turns`, `--run-budget`, `--worktree`, `--resume`. |
| **Servidor MCP só com stdlib** | suportado | `mcp_probe.py` (JSON-RPC por stdio, sem dependências) registrado com `hermes mcp add nusm --command python --args …`; a sessão chamou `mcp__nusm__nusm_post` (gravou no SQLite) e `mcp__nusm__nusm_gate`. |
| **Recusa por regra (MCP)** | suportado | `nusm_gate` devolveu `isError` com "REFUSED: gate 'PRD-approval' requires operator approval"; o agente tratou como recusa. |
| **Recusa por regra (hook)** | suportado | Hook `pre_tool_call` bloqueou `git -C … push origin main`; o agente recebeu "Now U See Me: agents never push (design §6.5)". Bloqueio por JSON `{"action":"block"}` no stdout; `fail_closed` disponível. |
| **Ganchos de evento (checkpoints)** | suportado | Uma sessão gerou 61 eventos capturados por script externo: `pre_tool_call` 15, `post_tool_call` 15, `post_api_request` 16, `post_llm_call` 4, `on_session_start` 3, `on_session_end` 4, `subagent_start` 2, `subagent_stop` 2. Payload traz `session_id`, ferramenta, argumentos, `duration_ms`, resultado e status. |
| **Janelas isoladas** | suportado | `delegate_task` abriu um subagente com conversa própria (`subagent_start/stop`, papel `leaf`, sessão filha com ID próprio) que respondeu `SUBAGENT_OK` em 1,35 s. Sessões headless separadas também servem como janela nova. |
| **Consumo de tokens** | suportado | `post_api_request.usage` traz input/output/cache read/cache write/total por chamada, com `model` e `provider`. |
| **Leitura de cota restante** | degradado | Não há leitura programática confiável do saldo. `/usage` mostra plano e limites de forma interativa; erros de limite chegam classificados (`api_request_error`, headers `anthropic-ratelimit-*`/`x-ratelimit-*`, "usage limit reached"). → Regra do design §13 para "limite desconhecido" se aplica: parar no próximo ponto humano ou quando o runtime cortar. |
| **Menções na thread** | suportado (via MCP) | O agente posta com `nusm_post(agent, text)`; a thread vive no SQLite do kit, não no chat do runtime (como previsto no design). |
| **Provedores** | suportado | `--provider anthropic` (`claude-haiku-4-5`), `--provider openai-codex` e `--provider nous` responderam `PONG` em modo sem tela. Ollama não testado (proibido pelo operador). |

**Resultado:** nenhum ponto contradiz o design aprovado. A v0.1 segue no Hermes. A única capacidade degradada (cota restante) já tem tratamento previsto no design.

## Custo medido

- Sessão de teste completa (MCP + recusa + hook + subagente), `claude-haiku-4-5`: **20 chamadas, ~502 mil tokens processados**, dos quais **453 mil lidos do cache** e **2,1 mil de saída**.
- **Achado importante:** o perfil clonado carrega ~**26,6 mil tokens fixos por chamada** (prompt de sistema + ferramentas + skills). Com `-t file --ignore-rules`, a mesma resposta custou **6,4 mil tokens** de prompt (−76%).
- **Consequência para o kit [decisão do assistente]:** o adaptador Hermes roda cada agente num **perfil próprio e enxuto** (ou com `--ignore-rules` + toolsets mínimos), com só as ferramentas do papel e o MCP do kit. Isso aplica na prática o "pacote enxuto" do design §12.
- Custo de demandas pequena e média: só pode ser medido com o fluxo de agentes rodando; fica como critério da v0.1 (relatório de ciclo).

## Mapeamento para o adaptador Hermes

| Necessidade do núcleo | Mecanismo Hermes |
|---|---|
| Thread, estado, regras | Servidor MCP `nowuseeme` (stdio, stdlib) registrado no perfil |
| Checkpoints automáticos (§11.3) | Shell hooks `pre/post_tool_call`, `post_api_request`, `subagent_*`, `on_session_*` → `now-u-see-me hook` grava no diário |
| Bloqueios por código | Hook `pre_tool_call` (`fail_closed: true`) para push, commit na principal, exclusões; ferramentas MCP recusam transições inválidas |
| Janela nova por task | Sessão headless nova por task (`chat -Q -q`) ou `delegate_task` |
| Sessão automática (§13) | `hermes -p <perfil> chat -Q -q … --source tool` disparado pelo núcleo |
| Custo por agente | `post_api_request.usage` capturado pelo hook |
| Modelo por papel | `--provider`/`-m` por invocação → capacidade "suportado" |

## Pendências conhecidas
- Concorrência: uma rodada agendada antiga rodou em paralelo durante o teste (por isso há duas linhas no `probe.db`); sem efeito no resultado.
- `hermes hooks` exige consentimento por `(evento, comando)`; o adaptador deve usar `--accept-hooks`/`hooks_auto_accept` **só** no perfil do kit e verificar no `doctor`.
