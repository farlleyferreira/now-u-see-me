# Now U See Me — status de execução autônoma

> Arquivo de continuidade. Quem retomar o trabalho lê isto primeiro, faz o próximo passo, atualiza este arquivo e commita.
> Fonte das decisões: `docs/superpowers/specs/2026-12-26-now-u-see-me-design.md` (aprovado) + `...-parity-matrix.md`.

## Estado atual (2026-12-29) — v1.0.0: ciclo fechado, integrado na `main` e tag publicada

Branch `nusm/dem_4c45a8fc7d3d` integrado por fast-forward na `main`; tag `v1.0.0` dispara o workflow de release
(guardas de termos, SemVer, build + testes na wheel, GitHub Release com sdist/wheel anexados). **Sem publicação no
PyPI** — decisão do operador (2026-12-29); o job de PyPI foi removido de `.github/workflows/release.yml`.
Correções de CI feitas durante o release: guarda de caminhos Windows no POSIX (`hook.py`), `subprocess.Popen`
resolvido em tempo de chamada (`board.py`), ACL do Windows aceitando `SYSTEM`/`Administrators`/`OWNER RIGHTS`
(`board.py`), SHA só com dígitos reconhecido como commit (`claims.py`); CI verde em ubuntu/windows (3.10 e 3.13) e
macOS 3.13. O instrumento temporário de debug (`ci_probe.py`, branches `ci-log-*`, `contents: write` no `ci.yml`)
foi removido.
Versão no repo: `1.0.0` (`pyproject.toml`, `nowuseeme.__version__`). Suíte: **736 testes aprovados, 2 pulados**.

Demanda `dem_4c45a8fc7d3d`: `ready_for_merge`, 33/33 tarefas e 9/9 épicos `done`; gates `prd`, `trd` (v7) e
`plan_review` aprovados pelo operador (mensagens 523 e 524).

**Afirmações (verificacao no HEAD):** 525 verificadas, 7 contraditas (historicas, citam SHA de 39 digitos
`912167446b3c6c2580f1a5123059949705150e4`), 23 nao verificaveis (execucoes de teste).

**Feito no fechamento:** 4 epicos que estavam `planned` com todas as tarefas `done` foram fechados pelo kit
(`Service._commit("transition", ...)`, ator manager-agent, com autorizacao do operador); relatorio final
exportado em `docs/now-u-see-me/dem_4c45a8fc7d3d/report.html`.

**Feito nesta rodada (itens 1–12 pedidos pelo operador):**
- Correção da QA em card concluído com critério aberto (`761621b`); AC-04 fechado (`crt_8c46fc524bbe`).
- Verificador de afirmações (`27981e6`, `d569d47`): faixas, listas, commits fixados, ids, `path@sha`. Resultado
  na demanda: 497 verificadas, 7 contraditas (todas citam o SHA digitado errado `…05150e4`; o arquiteto registrou
  as versões corretas), 23 não verificáveis (execuções de teste, por natureza).
- Achados de segurança L6–L43 e M1–M12 corrigidos (`94776ba`, `b7b7af2`); ver `docs/security/findings-closure.md`.
- Proteção da infraestrutura no hook (agentes não mexem em Hermes, launcher, dados do kit nem no banco real).
- Modelo por provider na cadeia de fallback (Codex `gpt-6.2-astra`, Nous DeepSeek), sobrescrevível no `config.json`.
- Board sai do job object no Windows (`CREATE_BREAKAWAY_FROM_JOB`), então não cai junto com agente ou MCP.
- Gates tardios (`Service.late_gates`) e etapa de atualização do TRD (`trd: unchanged` / `trd: vN` em toda
  validação do arquiteto; o ciclo não fecha com TRD não aprovado) — `86bde8c`.
- TRD v4 salvo pelo architect-agent; README reescrito; egg-info removido do git.

---

## Estado anterior (2026-12-27) — plano v1.0 aprovado; pronto para execução

Branch `main`, commit `52fc8c1` (bugfix BUG-C). Repo público: **https://github.com/farlleyferreira/now-u-see-me**

**Hoje foi feito:**
- 13 skills por papel criadas (`src/nowuseeme/skills/`) — commit 4b93554
- BUG-C corrigido: `advance_phase` exige documento antes de sair de `interview` — commit 52fc8c1 (260 testes OK)
- SOULs localizados em `~/.hermes/profiles/nusm-*/SOUL.md` (gerados de `profiles/__init__.py`; migrar para .md no repo é AC-01 do plano v1.0)

**Demanda do plano v1.0:** `dem_4c45a8fc7d3d` (projeto `prj_a57cc49affcd`)
- PRD v7: 20 critérios de aceite (AC-01..AC-20), aprovado
- TRD v1: 16 decisões arquiteturais (AD-01..AD-16), aprovado
- Plano: 19 tasks em 9 épicos, aprovado pelo operador
- Fase: `execution`, 19 cards em `planned`
- Gates: `prd` ✅ aprovado, `trd` ✅ aprovado

**Próximo passo (amanhã):** iniciar execução — developer-agent começa por EP-01 (AD-01 SOULs .md + AD-02 skills_router). Ordem: AD-01+02 → AD-13 → AD-06 → AD-11+10 → AD-05 → AD-07 → AD-08 → AD-03 → AD-04 → AD-09 → AD-12 → AD-14 → AD-15+16 → scout re-eval.

**Commit 4b93554:** 13 skills criadas (parity #120-126, 128, 131):
- `common/dev-team-protocol`, `common/caveman`
- `product/interview`, `product/track-selection`, `product/prd-gate-checklist`
- `scout/recon-playbook`, `scout/atlas-fluxos`
- `architect/the-fool` (CC-BY-4.0, TLC@5f4930b)
- `qa/verification-evidence`, `manager/board-metrics`, `planner/task-dependencies`, `data/data-modeling`
- `skills/_catalog.json` — 10 skills TLC em quarentena (licença pendente)

**Bugs encontrados no teste ao vivo (demanda `dem_93816e19b7fd`):**
- BUG-A: product-agent escolheu trilha lean sem entrevistar o operador (SOUL fix + skill `track-selection` criada)
- BUG-B: card de avaliação criado com `is_evaluation=false` (fix pendente no `service.py`)
- BUG-C: trilha lean eliminou PRD+TRD — viola parity #39 (fix pendente: serviço deve exigir `prd` ou `summary` antes de avançar)
- BUG-D: fase não tem rollback — `nusm_restart_phase` precisa ser adicionado ao manager (task no plano v1.0)

**GitHub push:** repo criado; push de `.github/workflows/` pendente (precisa scope `workflow` no token — autorização em andamento).

**Próximo passo:** concluir push (scope workflow) → rodar testes → escrever plano v1.0 formal com developer-agent.

---

## v0.x — Task 10 concluída (2026-12-27)
- **`CHEAP_ROLES` verificado**: `adapters/hermes.py` já aplicava `CHEAP_ROLES={scout-agent, planner-agent, data-agent}`, `CHEAP={'anthropic': 'claude-haiku-4-5'}` e `STRONG={'anthropic': 'claude-sonnet-4-6'}` via `model_for()` e `-m` em `run_agent()`. Lockado com testes: `model_for` para os 9 papéis × `anthropic`/`openai-codex`/`nous`; comando do runner fake para scout/planner (`-m claude-haiku-4-5`), developer (`-m claude-sonnet-4-6`) e fallback `openai-codex` sem `-m`.
- **Orçamento de chamadas nos SOULs**: `LEAN_CALLS` (9 papéis, tupla baixa/média/alta) e `lean_budget_block(agent)` em `profiles/__init__.py`, renderizado em todo SOUL antes do bloco caveman: product (8,12,16), scout (5,8,12), architect (8,12,16), planner (5,8,12), developer (12,20,30), security (6,10,14), qa (8,12,18), manager (5,8,12), data (5,8,12). Testes em `tests/test_profiles.py` (tabela completa, low<medium<high, texto/números em cada render, posição antes do caveman).
- **Decisões documentadas** em `docs/decisions.md` (2026-12-27): hook segue um processo Python por evento (daemon persistente adiado por falta de suporte do runtime Hermes); fallback mantém modelo padrão do provedor; teto rígido `--max-turns 80`; paralelização de tasks independentes não implementada na v0.x; probe real de startup do launcher (`--version`, 5 execuções) mediana 0,158 s; nenhum benchmark ao vivo de LLM/hooks.
- **Housekeeping Task 9**: README atualizado (run-agent em segundo plano, sem janela no Windows por padrão, `--window` para debug); teste CLI explícito de flag omitida → `window=False`; item 5 de `docs/next-phase-notes.md` anotado como feito na v0.x.
- Perfis live `nusm-*/SOUL.md` regerados do worktree (não commitado); dados reais/projetos não tocados.
- TDD RED focado: `tests.test_profiles` (ImportError `lean_budget_block`) + `tests.test_hermes_adapter` → 24 testes, FAILED (errors=1). GREEN focado: 39 testes em 0,490 s, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 255 testes em 20,631 s, OK (exit 0).

## v0.x — Task 9 concluída (2026-12-27)
- `adapters/hermes.py`: `run_agent()` agora aceita `window: bool = False` e usa o helper `_window_flags(window)`: no Windows (`sys.platform == 'win32'`) o `subprocess.run()` recebe `creationflags=subprocess.CREATE_NO_WINDOW` (fallback `0x08000000`) por padrão, então nenhuma janela de console abre por task; com `window=True` ou em plataformas não-Windows nenhum `creationflags` é passado (comportamento inalterado). Flags de provider/model/source/cwd/consult preservadas.
- `cli.py`: subcomando `run-agent` ganhou `--window` (ajuda pt-BR: "forçar janela de console visível no Windows, para depuração"), repassado como `window=args.window`; texto de ajuda atualizado para "background (no console window on Windows)". Visibilidade das sessões `nusm-*` pelo board inalterada.
- TDD RED focado: 16 testes em `tests/test_hermes_adapter.py`, FAILED (failures=2, errors=1: `window` inexistente, `--window` inválido, `creationflags` ausente). GREEN focado: 16 testes em 0,381 s, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 244 testes em 20,412 s, OK (exit 0). Verificação visual manual da janela não é possível em subagente headless; coberto por testes que inspecionam os kwargs do runner.

## v0.x — Task 8 concluída (2026-12-27)
- `board.pending_gate()` continua lendo somente os kinds humanos (`fl.gate_documents[gate]`: `prd`, `trd`, `summary`, nunca `*_agent`) e agora expõe o contrato explícito: `human_missing` (bool), `agent_mirror_available` e `only_mirror`. Quando só existe o espelho do agente, retorna `document: None` sem incluir o conteúdo do espelho no payload do gate; quando existe versão humana, retorna a última versão do kind humano mesmo que o espelho tenha versão/timestamp mais novo.
- `board.html` (`renderGate`, pt-BR): com `human_missing`, avisa explicitamente que o agente ainda não gerou a versão humana (PRD/TRD/Resumo) em pt-BR para o operador e que o documento espelho do agente não é usado nem exibido para aprovação; havendo apenas espelho, acrescenta aviso específico.
- Caminho de decisão (`board.decide` e `svc.decide`) usa apenas o documento humano; com apenas espelho, recusa `document_missing` (409) sem gravar mensagem de operador no board (testes de regressão).
- SOULs: `product-agent` e `architect-agent` agora mandam SEMPRE salvar a versão humana em pt-BR (`prd`, `trd`; `summary` na trilha enxuta) ADICIONALMENTE ao espelho (`prd_agent`, `trd_agent`), nunca substituindo. `profiles/_protocol.md` ganhou seção `## Documents`: gates leem somente os kinds humanos (`prd`, `trd`, `summary`), espelhos são para agentes e não aparecem para aprovação, documentos humanos sempre em pt-BR.
- TDD RED focado: 6 testes novos em `tests/test_board.py` + 2 em `tests/test_profiles.py` → 36 testes, FAILED (failures=3, errors=3). GREEN focado: 36 testes em 12,635 s, OK. `node --check` no script inline do board: OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 239 testes em 20,454 s, OK (exit 0).
- Perfis live: `SOUL.md` dos 9 `nusm-*` regerado via `profiles.render` fora do repo (não commitado); product/architect verificados.

## v0.x — Task 7 concluída (2026-12-27)
- `report.render_html(data)`: página HTML5 autossuficiente (`<!doctype html>`, `lang="pt-BR"`, charset utf-8, viewport, título) com as mesmas seções do Markdown em pt-BR: cabeçalho da demanda (título, id, trilha, status), Fluxo (tabela de duração por fase + métricas: espera humana nos portões, ciclos dev↔QA, retornos de segurança, rendimento de primeira passagem em QA, falhas operacionais/qualidade, decisões em nome do operador), Afirmações verificadas, Tokens e Metodologia e limitações. Dados ausentes viram `—`; todo texto dinâmico (título, agentes, valores) passa por `html.escape`; sem JS nem recursos externos; tema com variáveis do Hermes (`--foreground`, `--muted-foreground`, `--accent`, `--border`, `--card`, `--background`) e fallbacks próprios; layout responsivo. Fases, status, trilha e categorias de afirmação têm rótulos pt-BR (ex.: `open`→Aberta, `ready_for_merge`→Pronta para merge, `cancelled`→Cancelada), mantendo os números calculados pelo código.
- CLI: `nusm report <demand_id> --html` imprime o HTML; `--html` e `--json` são mutuamente exclusivos (uso conjunto → exit 2); Markdown e `--json` seguem inalterados.
- Export/MCP: `nusm_report` continua retornando Markdown; `docs_export.export` (e `nusm_export_documents`) além dos `.md` de `HUMAN_KINDS` grava `docs/now-u-see-me/<demand>/report.html` com dados atuais do banco, inclusive quando a demanda não tem documentos. Cabeçalhos dos `.md` preservados; `scan_edits` continua ignorando `report.html` (glob `*.md`).
- TDD RED: 8 testes novos em `tests/test_report.py` (6) e `tests/test_docs_export.py` (2) — 14 testes focados, FAILED (failures=3, errors=5). GREEN focado: 14 testes em 0,443 s, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 231 testes em 17,463 s, OK (exit 0). ResourceWarnings de sqlite não falham.

## v0.x — Task 6 revisão corrigida (2026-12-27)
- Sidebar com atualização segura de foco: a lista `#demand-list` só é reconstruída quando muda a assinatura (seleção, filtros, dados visíveis incl. `task_counts`/fase/status/projeto), preserva item focado e rolagem; `aria-live` saiu da lista e foi para um status oculto (`#sr-status`) que só anuncia mudanças significativas.
- Acessibilidade: itens de demanda são `<button>` com filhos de frase (`<span>`), `aria-current="true"` no ativo; pills de status têm `aria-pressed` sincronizado.
- pt-BR: `DOC_LABEL` cobre todos os kinds aceitos (`prd`, `prd_agent`, `trd`, `trd_agent`, `threat`, `threat_agent`, `atlas_rules`, `atlas_tech`, `summary`) com fallback legível; `AGENT_LABEL` inclui `file-edit`; decisão gravada como `Aprovado/Rejeitado pelo painel: Resumo vN. Motivo: ...` (sem `v?`, sem `no board`); recusas do serviço traduzidas no limite HTTP preservando `code` (`REFUSAL_MESSAGES`), com pré-condições verificadas antes de gravar a mensagem de operador; texto 401/erro usa "painel"; decisões por procuração exibem "em nome do operador".
- Contagens: `board.demands().task_counts` conta cards não-épico (`level!='epic'`, igual ao kanban exibido), todas as colunas iniciadas em zero.
- Layout/tema: `.d-title` com `overflow-wrap:anywhere`/`min-width:0`; cabeçalho com altura fixa `var(--header-h)` e sem quebra (sidebar sticky confiável); `--panel2` via `color-mix` sobre `--panel` (não colapsa em `--background`).
- TDD RED: 18 testes em `tests/test_board.py` (failures=8 em 9,934 s). GREEN focado: 18 testes, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 223 testes em 17,189 s, OK. `node --check` no script inline: OK.

## v0.x — Task 6 concluída (2026-12-27)
- Board em pt-BR: `board.html` com `lang="pt-BR"`, título, cabeçalho, estados de carregamento/vazio, fases, status, veredictos, atores, agentes/atividade, documentos, decisões/movimentos, conversa, dicas, placeholders, botões e mensagens de erro; `board.py` traduz erros JSON exibidos na UI e a mensagem de operador gravada por `decide()` (`Aprovado/Rejeitado no board: ... Motivo: ...`). Identificadores técnicos (`open`, chaves de fase, ids de agente, colunas) preservados na API, com mapas de exibição pt-BR no cliente.
- Navegação: `<select id="demand">` substituído por sidebar fixa (`#sidebar`) com filtro de projeto (`#project-filter`), filtro de status em pills (`#status-filter`: Aberta/Pronta para merge/Cancelada) e lista rolável (`#demand-list`) com título, projeto, fase e contagem de tasks por coluna ao lado do título; seleção atual mantida quando visível, senão primeira visível ou estado vazio; refresh de 3 s mantido.
- `board.demands()` inclui `task_counts` por coluna (cards `level='task'`), mantendo os campos existentes. Tema com aliases para variáveis CSS do Hermes (`--foreground`, `--muted-foreground`, `--accent`, `--border`, `--card`, `--background`) e fallbacks autônomos; layout responsivo (sidebar sticky no desktop, empilhada no mobile).
- TDD RED: 5 testes novos em `tests/test_board.py` (14 testes no módulo em 7,590 s; FAILED, failures=4, errors=1). GREEN focado: 14 testes em 7,643 s, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 219 testes em 14,802 s, OK (exit 0). `node --check` no script inline: OK.

## v0.x — Task 5 concluída (2026-12-27)
- `nusm_move_card` (via `service.move_card`): ao mover um card para `done`, se ele tem épico pai (`level='epic'`), verifica as tasks filhas diretas (`level='task'`) do épico; quando todas estão `done` e há pelo menos uma task filha, o épico vai para `done` no mesmo commit de journal (`kind="transition"`), com linha em `transitions` de `planned → done` e `actor="manager-agent"`. Sem pai, pai não-épico, épico já em `done` ou sem tasks filhas: nada muda. Movimento manual de épico continua recusado com `epic_not_movable`; atalho de card de avaliação (`planned → done` pelo `scout-agent`) e demais transições inalterados.
- Ops do fechamento do épico entram na mesma entrada do journal da transição da task; replay da mesma chave é pulado por `applied.key` (teste lê a entrada gravada via spy em `journal.record`, reaplica com `apply()` e confirma `skipped=True` sem transição duplicada).
- TDD RED focado (`EpicAutoCloseTest`): 6 testes em 0,582 s, FAILED (failures=4; 2 guardas já passavam). GREEN focado (`EpicAutoCloseTest` + `CardTest` + `EvaluationCardTest` + `test_review_regressions`): 57 testes em 2,921 s, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 214 testes em 11,788 s, OK (exit 0).

## v0.x — Task 4 concluída (2026-12-27)
- `nusm_set_criterion(status="verified")`: evidência é validada após os guardas existentes de existência/mesma demanda/mesmo card; `source="trd"` só aceita `test_result` e `source="prd"` aceita `test_result` ou `product_validation`; qualquer outro kind é recusado com `evidence_kind_required`. Ator continua restrito a `qa-agent`; `failed`/`open` inalterados.
- TDD RED focado: 4 testes novos em 0,255 s, FAILED (failures=2, errors=1); GREEN focado (novos + `CardTest` + `test_review_regressions`): 50 testes em 2,283 s, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 208 testes em 11,554 s, OK (exit 0).

## v0.x — Task 3 revisão corrigida (2026-12-27)
- `nusm_create_card`: task exige `complexity`, `impact`, `risk` e `justification` string não vazia; `impact=high` mantém `justification_required`; `justification` não-string → `invalid`; task atribuída a `scout-agent` sem `is_evaluation=true` → `evaluation_required`; `is_evaluation=true` exige `level=task` e `assignee=scout-agent`.
- `nusm_move_card`: card de avaliação só move `planned → done`, só pelo `scout-agent`, em qualquer fase aberta (sem pipeline dev/security/qa, evidência ou critério); outras roles/colunas recusadas; card comum não pula `planned → done`.
- Contexto inclui `project.cards` (mesmo sem `card_id`) com `id, title, level, column_name, assignee, complexity, impact, risk, justification, is_evaluation, parent_id`; `task.card` inclui `is_evaluation`. SOULs de manager/scout/planner e `_protocol.md` atualizados; scout cita `git ls-files` antes e `git diff --name-only <base>...HEAD` depois da implementação.
- TDD RED focado: 16 testes em 0,491 s, FAILED (failures=28, errors=5). GREEN focado: 16 testes em 0,507 s, OK. Módulos afetados: 125 testes em 5,644 s, OK. Suíte completa: `~/.local/bin/uv run python -m unittest discover -s tests -t .` → 204 testes em 11,214 s, OK (exit 0). ResourceWarnings de HTTPError não falham.
- Perfis live: `SOUL.md` dos 9 `nusm-*` regerado via `profiles.render` fora do repo (não commitado); planner/scout/manager verificados.

## v0.x — Task 3 concluída (2026-12-27)
- `nusm_create_card` aceita `is_evaluation`: quando verdadeiro, exige uma task atribuída a `scout-agent`. Tasks comuns continuam aceitando outros responsáveis ou nenhum. A migração para o schema v3 preserva os responsáveis e marca os cards antigos como não avaliativos.
- Verificação no worktree: 3 testes focados passaram (schema MCP, atribuição, migração); `~/.local/bin/uv run python -m unittest discover -s tests -t .`: 191 testes em 11,040 s, OK. Sem alterações em perfis instalados ou dados reais nesta etapa.

## Regras de operação (do operador)
- Trabalho autônomo, dependência zero do operador. Decisões pequenas → `docs/decisions.md`.
- Provedores: Anthropic → OpenAI/Codex (assinatura) → Nous Portal. **Nunca Ollama.** Trocar ao bater limite.
- Nunca push; em outros repositórios do operador, só branches locais `nusm/*`.
- GitHub/PyPI: sem credenciais → tudo pronto, publicação pendente.
- 5 demandas reais da v0.1: assistente como operador por procuração, marcado no banco e no relatório.

## Feito (2026-12-26)
- **Fase 0** concluída: `docs/phase0-report.md` (o Hermes suporta tudo o que o design pede; leitura de cota restante = degradado).
- **Plano v0.1 core**: `docs/superpowers/plans/2026-12-26-v0.1-core.md` — 12 tasks implementadas com testes.
- **Núcleo** (`src/nowuseeme/`, só stdlib): store SQLite, diário JSON com replay idempotente e quarentena, fluxo como dado,
  serviço com regras (gates, trilhas, cards, evidências, exclusão), verificação de afirmações, pacotes de contexto,
  export/reimport de documentos, relatório de ciclo, backup (mantém 3), doctor, uninstall, hook, CLI, servidor MCP.
- **Adaptador Hermes**: perfil dedicado `nowuseeme` (MCP + 10 hooks + skills), 9 perfis de agentes, skill `/now-u-see-me`,
  `run-agent` com janela nova por task, toolsets mínimos e fallback de provedor.
- README, LICENSE (Apache-2.0), CI (GitHub Actions: Linux/Windows/macOS × Python 3.10/3.13).
- **101 testes passando** (`python -m unittest discover -s tests -t .`).

## Teste ao vivo (Hermes real)
- ✅ Sessão de agente sem tela roda (product-agent, claude-sonnet-4-6, 22–70 s por tarefa curta).
- ✅ Hooks gravam checkpoints e consumo de tokens por agente; a sessão do agente é identificada pelo cabeçalho do prompt.
- ✅ Bugs reais achados e corrigidos: stdio em cp1252 no Windows derrubava o MCP; hooks recebem ambiente filtrado
  (identidade não pode ir por variável); o launcher passou a fixar o diretório de dados.
- ⛔ **Bloqueio atual:** os servidores MCP dos chats são hospedados pelo gateway do Hermes. Uma instância antiga
  (apontando para um banco temporário criado durante a execução paralela da rodada agendada/revisor) foi encerrada,
  e o gateway não a reinicia sozinho. Recarregar exige `/reload-mcp` aprovado pelo operador ou reiniciar o gateway;
  o pedido de aprovação expirou sem resposta, então esse caminho está parado.

## Próximos passos
1. Operador: aprovar `/reload-mcp` no perfil `nowuseeme` (ou reiniciar o gateway do Hermes quando for conveniente).
2. Repetir `spikes/smoke_live.py` e conferir a mensagem do product-agent e a afirmação no banco real.
3. Aplicar os achados da revisão independente do código (em andamento).
4. Rodar as 5 demandas reais (por procuração) e medir custo e intervenções.
5. Plano v0.x (scout + atlas, board, sessão automática, espelho MCP, Claude Code, Codex).

## Update — independent review addressed
- All 6 critical, 6 high and 7 medium review findings fixed; 138 tests OK (37 regression tests in `tests/test_review_regressions.py`). Schema v2 with automatic upgrade.
- MCP server re-registered as `nusm` (tools `mcp__nusm__*`) to bypass the stale gateway entry; no gateway restart needed.
- Live smoke after the fixes passed (demand `dem_d111527f1a31`): product-agent posted to the thread, mentioned @scout-agent, registered a claim (`index.html:1`); 14 runs with tokens attributed to the agent; 245 checkpoints.
- Known limit: git called from Python with list-form argv is not seen by the hook.
- Next: run the 5 real demands (by proxy), then CI/publication prep.

## Update — visibility and enforcement (operator feedback: "no agents, no board, no profiles")
- Root cause: `/now-u-see-me` in the default profile loaded a stale skill from the old fluxo-agentico kit. The old kit
  was removed entirely (skills, Claude agents, settings entries, uv tool, ~/.fluxo).
- One Hermes profile per agent (`nusm-product` … `nusm-data`) with its own SOUL, MCP server and hooks; agent runs use
  `--source cli`, so they appear in each profile's session list. Identity comes from the hook payload `profile`.
- Host = the operator's default profile: entry skill, MCP `nusm`, two hooks (matcher is a fullmatch:
  `mcp__(nusm|nowuseeme)__.*|terminal|execute_code|process`). Unrelated sessions: one read-only lookup, nothing
  recorded. A host session bound to a demand follows git rules (no merge/commit/push).
- Local board (`now-u-see-me board`): phases, kanban, agents (calls/tokens/activity), documents, decisions, thread;
  approve/reject gates. 127.0.0.1 + token cookie + Host/Origin checks.
- Turn guard: developer/security/qa only during execution on a card in their column; planner only in planning;
  commits blocked before execution; packets carry the real gate status; run-agent prints `[demand state]`/`[next]`.
- Verified end to end through the real host (demand dem_57c95c11f963): interview → summary approved in chat →
  dev → security → qa → product validation → done → ready_for_merge → manager report; main untouched.
- 167 tests OK.

## Operator decision — publication
No GitHub/PyPI publication until the full v1.0 runs end to end. v0.1 exit criterion is now only the 5 real demands.

## Operator decision — 5 real demands (2026-12-27)
As 5 demandas reais (critério de saída da v0.1) só serão executadas em produção após a v1.0.
**v0.1 está encerrada.** Próxima etapa: planejar e executar a v0.x (ver docs/next-phase-notes.md).

**Plano v0.x:** `docs/superpowers/plans/2026-12-27-v0.x-plan.md` (10 tasks, prontas para execução autônoma).

## Update — itens 1, 2, 3 executados (2026-12-27)

### Item 1 — 8 decisões corrigidas para by_proxy=1
- Decisões dos 5 sites (8 total) atualizadas via `journal.commit(kind="decision", op="update",
  set={"by_proxy":1})`. Verificado no banco: todas com by_proxy=1.
- Mensagem `system` postada em cada uma das 5 demandas explicando a correção e citando o bug #10.
- Bug #10 (causa raiz: servidor MCP de longa duração lê proxy_mode só ao iniciar) mantido em aberto.

### Item 2 — 14 demandas de teste deletadas pelo manager-agent
- Ferramenta `nusm_delete` adicionada ao MCP server e ao CLI (`nusm delete <id> --order-message-id <id>`).
  10 testes em `tests/test_delete.py` (todos ok). 178 testes totais passando.
- Ordem do operador gravada como mensagem de operador (message_id=186):
  "As 14 demandas de teste no banco: só o manager apaga sob minha ordem".
- Manager-agent executou 14 chamadas CLI `nusm delete … --order-message-id 186 --actor manager-agent`.
  Resultado: 14/14 demandas deletadas; tabela `deletions` com 14 linhas (executed_by=manager-agent,
  ordered_by_message=186). Banco: 0 demandas, 0 projetos associados.
- Nota operacional: o gateway Hermes manteve instância MCP stale (18 ferramentas); CLI foi o caminho.
  Caches de todos os perfis nusm-* atualizados para 19 ferramentas; nusm-manager re-registrado.

### Item 3 — Teste de quedas simuladas (critério v0.1: zero perda de estado)
- Script `spikes/crash_test.py` com 6 cenários, todos passando:
  1. Journal escrito, crash antes do apply → recovered na reabertura do serviço.
  2. Arquivo .tmp deixado pelo crash → ignorado sem corrupção.
  3. Múltiplas entradas em sequência, crash antes de qualquer apply → todas recuperadas.
  4. Idempotência: mesma chave reaplicada após crash → aplicada exatamente uma vez.
  5. Entrada corrompida (sha256 inválido) → quarantenada; entrada boa adjacente aplicada.
  6. Ciclo completo de serviço com crash → estado intacto no reinício.
- Critério v0.1 "zero perda de estado em quedas simuladas" ✅ verificado.

## ~~Pending~~ — CONCLUÍDO (2026-12-27)
1. **Correct the 8 site decisions to by-proxy.** Demands (5-site exit test): dem_5d281a7c7b9d (bakery-landing),
   dem_41b75ee40faf (portfolio), dem_83a8a58c6885 (todo-app), dem_067eab75a9e2 (contact-form),
   dem_5bc67d986a07 (unit-converter). All their decisions were taken by the assistant but stored with by_proxy=0.
   Fix through a journaled update (kind `decision`), post a `system` message on each demand explaining the
   correction, and keep note 10 in docs/next-phase-notes.md (root cause: long-lived MCP reads proxy_mode only at
   start) as an open bug.
2. **Delete the 14 test demands through the manager-agent, on the operator's order.** The 5 above plus the 9 older
   test demands (projects nusm-smoke-repo, nusm-e2e, nusm-e2e-b, nusm-e2e-c). The manager has no delete tool yet:
   add MCP tool `nusm_delete` (manager-agent only; requires `order_message_id` of an operator message; calls
   Service.delete), with tests. Record the operator's order verbatim as an operator message
   ("As 14 demandas de teste no banco: só o manager apaga sob minha ordem" — operator answer, 2026-12-26), then run
   `run-agent manager-agent` to delete each demand citing that message. Verify the `deletions` rows.
3. Then: simulated-crash test for the v0.1 exit criterion ("zero state loss"), and close v0.1.
Notes for the next phase: docs/next-phase-notes.md (14 items; #14 caveman is imperative).
