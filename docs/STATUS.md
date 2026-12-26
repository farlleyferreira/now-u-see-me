# Now U See Me — status de execução autônoma

> Arquivo de continuidade. Quem retomar o trabalho (sessão, job agendado ou subagente) lê isto primeiro, faz o próximo passo, atualiza este arquivo e commita.
> Fonte das decisões: `docs/superpowers/specs/2026-12-26-now-u-see-me-design.md` (aprovado) + `...-parity-matrix.md`.

## Regras de operação (do operador)
- Trabalho autônomo, dependência zero do operador. Não perguntar; decisões pequenas → registrar em `docs/decisions.md`.
- Provedores para sessões abertas: Anthropic → OpenAI/Codex (assinatura) → Nous Portal. **Nunca Ollama.** Trocar ao bater limite.
- Modelos baratos para tarefas mecânicas; fortes para revisão/decisão.
- Nunca push, nunca commit na `main` de repositórios do operador além deste; neste repo, commits locais em `main` são permitidos até existir CI.
- GitHub/PyPI: sem credenciais → preparar tudo e deixar como único passo pendente.
- 5 demandas reais da v0.1: rodar em projetos de `C:\Projetos`, assistente como operador por procuração, marcado como tal no banco e no relatório; só branches locais `nusm/*`.
- Parar e registrar aqui se: a fase 0 contradizer o design aprovado de forma que mude o produto.

## Fase 0 — Hermes (em andamento)
Perfil descartável: `nusm-phase0` (clonado do default; tem hooks de teste e MCP `nusm`). Artefatos: `spikes/phase0/`.

| Capacidade | Resultado | Evidência |
|---|---|---|
| Execução sem tela | ✅ `hermes -p nusm-phase0 chat -Q -q "..." --provider anthropic -m claude-haiku-4-5 --source tool` respondeu em ~5 s | sessão `local-c32c84c0…` |
| Servidor MCP só stdlib | ✅ registrado (`hermes mcp add nusm --command python --args .../mcp_probe.py`), handshake e `tools/list` ok (2 tools) | `hermes -p nusm-phase0 mcp list` |
| Ganchos de evento | ⏳ configurados (10 eventos → `hook_probe.py`, bloqueia `git push`), falta rodar sessão e ler `hook-events.jsonl` | docs: shell hooks com `pre_tool_call` bloqueante, `subagent_start/stop`, `post_api_request`, `post_compaction` |
| Janelas isoladas | ⏳ `delegate_task` (subagente com conversa própria) — testar dentro de sessão headless + hook `subagent_start/stop` | |
| Leitura de cota | ⏳ verificar se `post_api_request`/`api_request_error` trazem uso/limites; procurar `hermes insights`/uso | |
| Menções na thread | ⏳ testar: agente posta via `nusm_post` e menciona o próximo; MCP grava no SQLite | |
| Recusa por regra | ⏳ `nusm_gate` deve recusar; hook deve bloquear `git push` | |
| Custo real | ⏳ demanda pequena e média | |
| Provedores | ✅ Anthropic headless. ⏳ `openai-codex` e `nous` headless | |

### Próximos passos
1. Rodar uma sessão headless no perfil `nusm-phase0` que: chame `nusm_post`, tente `nusm_gate`, rode `git push` num repo temporário (deve ser bloqueado), use `delegate_task` uma vez. Ler `spikes/phase0/hook-events.jsonl` e `probe.db`.
2. Testar provedores `openai-codex` e `nous` com `-Q -q "Reply exactly: PONG"` (descobrir nomes exatos com `hermes chat --provider` / docs).
3. Investigar leitura de cota/uso.
4. Escrever `docs/phase0-report.md` (matriz de capacidades com evidência) e atualizar §14/§16 do design só se necessário (registrar em `docs/decisions.md`).
5. Escrever o plano da v0.1 em `docs/superpowers/plans/` (skill `superpowers:writing-plans`): núcleo independente de runtime primeiro (store SQLite, diário, regras, CLI, MCP, pacotes de contexto, relatório), depois adaptador Hermes e perfis.
6. Executar o plano por TDD (`unittest` stdlib), commits pequenos.
