<!-- nowuseeme: kind=trd version=3 sha256=d03152ac5f685deef2952c509a2a5313312d0d212976f2b16e773cedd1c99a52 -->
# TRD — Plano de Implementação v1.0 (versão 3)

**Demanda:** dem_4c45a8fc7d3d  
**Versão do TRD:** 3  
**SHA de referência:** b97433467231d18afaab03b657443a38e36bb7e0  
**Data:** 2026-12-28  
**Trilha:** standard  
**Autor:** architect-agent  

---

## 1. Objetivo

Este documento reconcilia o TRD v2 com o código no HEAD do branch `nusm/dem_4c45a8fc7d3d` (SHA b97433467231d18afaab03b657443a38e36bb7e0). Correções desta versão (v3):

- **Schema até v13 / componentes**: a tabela de migrações agora inclui v12 (`notifications`, AD-21 / CARD-NOTIFY) e v13 (`dispatcher_items` + `card_audits`, AD-22 / CARD-FLOW-OPS); `notify.py` e `dispatcher.py` entram na seção de componentes (seção 5).
- **AD-14 (token)**: o `session_secret` é entregue ao processo filho por **stdin** em `adapters/hermes.py` (`run_agent()` chama `runner(cmd, input=session_secret, text=True, ...)`), nunca por argv, ambiente ou banco. A nota incorreta "divergência corrigida v1 → v2" foi removida.
- **AD-20 (métricas)**: implementada sem alteração de schema; faixas de expectativa, denylist e metas de estimativa ficam na tabela `meta` existente; o project root é redigido como rótulo sha256.
- **AD-20 a AD-24**: marcadas como implementadas com os commits de cada card (METRICS-A 1368d66 + 6f71103, NOTIFY fb69651, FLOW-OPS 0fa3767, HEALTH-DOCS 4970f20, README-CODEX 277e3f9).
- **Referências**: todas as referências por número de linha (`arquivo.py:NNN`) foram substituídas por arquivo + nome de função/símbolo, para o documento não divergir do código.

As reconciliações da v2 permanecem válidas (AD-04/M-01, AD-14 reserva atômica, AD-15 `parse_learning`, AD-16 `meta.schema_version` + sidecar `.sha256`, atlas com `.drawio`, endurecimento AC-12, FINDING-M17).

---

## 2. Decisões de Arquitetura

### AD-01 — SOULs como arquivos .md no repositório

**Problema:** `profiles/__init__.py` gerava os 9 SOULs de agente inline em Python; nenhum arquivo `.md` existia no repositório; a instalação do adaptador Hermes não tinha fonte estável de conteúdo.

**Decisão:** Extrair cada SOUL para `src/nowuseeme/profiles/souls/<agente>.md`; `profiles/__init__.py` lê via `importlib.resources`; adaptador Hermes instala a partir do conteúdo do arquivo.

**Arquivos afetados:** `src/nowuseeme/profiles/souls/*.md` (×9), `src/nowuseeme/profiles/__init__.py`

**CI:** `tests/test_souls.py` — `render(agent) == Path(soul_file).read_text()`

**Rastreabilidade:** AC-01

---

### AD-02 — `skills_router.py` e sistema de roteamento de skills

**Problema:** `skills_router.py` ausente; 13 skills existentes nunca chegavam ao pacote de contexto do agente.

**Decisão:** `route(role, card_type) -> list[str]`; catálogo em `src/nowuseeme/skills/catalog.json` (id, path, roles, license, pin); `context.build()` adiciona `project["skills"]` via roteamento.

**Arquivos afetados:** `src/nowuseeme/skills_router.py`, `src/nowuseeme/skills/catalog.json`, `src/nowuseeme/context.py`

**CI:** passo `skills-lint` valida entradas, pins e licenças.

**Rastreabilidade:** AC-02

---

### AD-03 — Hook daemon HTTP 18766

**Problema:** Hooks de evento precisavam de um processo persistente para não bloquear o agente e para manter uma conexão SQLite de longa duração.

**Decisão:**
- Arquivo: `src/nowuseeme/hook_daemon.py`
- Porta: `localhost:18766`; stdlib apenas: `http.server` + `threading`
- Token no pidfile `{NUSM_HOME}/hook-daemon.pid` (JSON: pid, port, token) com permissões 0o600; diretório 0o700
- `hook_client`: auto-start via `Popen(start_new_session=True)`; Windows: `DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP`
- Conexão SQLite persistente (WAL, `check_same_thread=False`); `idle_timeout=30min`
- Doctor: `GET /health`; `--fix` reinicia
- Meta de latência: ≤2ms loopback

**Arquivos afetados:** `src/nowuseeme/hook_daemon.py`, `src/nowuseeme/hook_client.py`

**Rastreabilidade:** AC-17

---

### AD-04 — Multi-sessão / multi-board com isolamento por operador

**Problema:** Uma única instância do board sem isolamento impedia múltiplos operadores e múltiplos boards simultâneos.

**Decisão:**
- **Migração M-01** (`_UPGRADES[7]` em `store.py`): `CREATE TABLE board_sessions(session_id TEXT PRIMARY KEY, operator_id TEXT NOT NULL DEFAULT 'default', port INTEGER UNIQUE NOT NULL, token TEXT NOT NULL, pid INTEGER NOT NULL, started_at REAL NOT NULL)`
- `board.py`: filtro `session_id` em todas as consultas; rota `GET /api/sessions` (`_Handler.do_GET` em `board.py`) retorna `session_id, operator_id, port, pid, started_at`
- `operator_id` lido de `NUSM_OPERATOR` env (`get_operator_id()` em `board.py`; padrão: `'default'`)
- Teste de isolamento: `tests/test_board_isolation.py`

**Divergência corrigida (v1 → v2):** A v1 descrevia `ALTER TABLE board_sessions ADD operator_id` e `port INTEGER UNIQUE`; a implementação real é uma `CREATE TABLE` completa em `_UPGRADES[7]` (`store.py`).

**Arquivos afetados:** `src/nowuseeme/board.py`, `src/nowuseeme/store.py` (_UPGRADES[7])

**Rastreabilidade:** AC-18

---

### AD-05 — Exportação HTML para documentos

**Problema:** Documentos (PRD, TRD, resumo, relatório) existiam apenas como Markdown; nenhuma visualização HTML autocontida disponível.

**Decisão:** `docs_export.py`: `render_doc_html(kind, content) -> str`; CSS inline, sem CDN, sem dependências externas; `export()` gera `prd.html`, `trd.html`, `summary.html` ao lado dos `.md`; mesmo padrão de `render_html()` em `report.py`.

**Arquivos afetados:** `src/nowuseeme/docs_export.py`

**Rastreabilidade:** AC-13

---

### AD-06 — Gate `plan_review` ativo por padrão

**Problema:** Reversão de design #36 (msg 242 do operador) reinclui o gate `plan_review` entre planejamento e execução.

**Decisão:** `flows/default.json`: adiciona `"plan_review"` ao array de gates; `Service.move_card()` em `service.py` recusa moves para `dev` enquanto o gate estiver pendente (`gate_pending`); `nusm_decide(gate="plan_review")` obrigatório.

**Arquivos afetados:** `src/nowuseeme/flows/default.json`, `src/nowuseeme/service.py`

**Rastreabilidade:** AC-14

---

### AD-07 — CLI do operador para cards

**Problema:** Reversão de design #73 (msg 242 do operador) reinclui os comandos de card para o operador.

**Decisão:** `cli.py`: subcomandos `nusm card create|block|prioritize|move`; camada de serviço valida as regras de movimento existentes (`MOVE_ROLES`: adiciona `"operator"` para colunas `planned/dev` e `validation/done`); moves inválidos rejeitados com mensagem legível, sem stack trace; `tests/test_cli_card.py` cobre 4 subcomandos.

**Arquivos afetados:** `src/nowuseeme/cli.py`, `src/nowuseeme/service.py`

**Rastreabilidade:** AC-15

---

### AD-08 — Limite WIP + paralelismo + dependências de cards

**Problema:** Sem limite de trabalho em progresso, o manager podia despachar tarefas sem controle de concorrência.

**Decisão:**
- **Migração M-02** (`_UPGRADES[5]` em `store.py`): `ALTER TABLE demands ADD COLUMN wip_limit INTEGER NOT NULL DEFAULT 3`
- **Migração M-03** (`_UPGRADES[6]` em `store.py`): `CREATE TABLE card_deps(card_id, depends_on, PRIMARY KEY(card_id, depends_on))`
- Global: `{NUSM_HOME}/config.json` com `{"global_wip_limit": 10}`
- `Service.move_card(to_column="dev")` em `service.py`: conta cards em dev ≥ wip_limit → `Refused(wip_limit_reached)`
- `nusm_context` retorna cards planejados sem dependências não satisfeitas

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/store.py`

**Rastreabilidade:** AC-16

---

### AD-09 — Adapters Claude Code e Codex

**Problema:** Sem adapters formalizados, a instalação em Claude Code e Codex era manual e não determinística.

**Decisão:**
- `adapters/claude_code.py`: `install=AGENTS.md`; capacidades: `{isolated_windows: degraded, event_hooks: degraded, headless: degraded, quota_reading: absent, model_per_role: absent}`
- `adapters/codex.py`: capacidades definidas em `CAPABILITIES` (ver AD-24)
- Interface: `install()`, `uninstall()`, `generate_agents(check=False)`, `open_headless_session()`
- `tests/test_adapters_sim.py`: mock de subprocess, verificação de arquivos gerados

**Arquivos afetados:** `src/nowuseeme/adapters/claude_code.py`, `src/nowuseeme/adapters/codex.py`

**Rastreabilidade:** AC-05, AC-08

---

### AD-10 — Pipeline de release (tag → SemVer → PyPI)

**Decisão:**
- `.github/workflows/release.yml`: disparado por tag `v*`; passos: forbidden-terms check, build, PyPI OIDC, GitHub Release + changelog
- `scripts/semver.py`: conventional commits → SemVer
- `ci.yml`: adiciona passo `doctor` (`NUSM_DOCTOR_RUNTIME=0`) e passo `skills-lint`

**Arquivos afetados:** `.github/workflows/release.yml`, `.github/workflows/ci.yml`, `scripts/semver.py`

**Rastreabilidade:** AC-11

---

### AD-11 — Doctor `--fix` e saída `--json`

**Decisão:**
- Itens reparáveis: `data_dir`, `legacy_profiles`, `orphan_daemon`
- `--json`: `{schema_version: 1, checks: [...]}`
- Códigos de saída: 0=ok, 1=fail, 2=usage, 3=refused
- `--fix` não causa perda de dados

**Arquivos afetados:** `src/nowuseeme/doctor.py`, `src/nowuseeme/cli.py`

**Rastreabilidade:** AC-07

---

### AD-12 — Skills por papel e catálogo de terceiros

**Decisão:** `src/nowuseeme/skills/<papel>/SKILL.md` para 9 papéis; `catalog.json` com pins e licenças de terceiros; CI lint valida entradas, pins e licenças.

**Arquivos afetados:** `src/nowuseeme/skills/*/SKILL.md`, `src/nowuseeme/skills/catalog.json`

**Rastreabilidade:** AC-02 (suporte)

---

### AD-13 — `nusm_restart_phase`

**Decisão:** Apenas `manager-agent`; apenas fases abertas; entrada no journal `{type: restart_phase, from, actor, ts}`; MCP tool + comando CLI + testes de rollback (`Service.restart_phase()` em `service.py`).

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/mcp_server.py`, `src/nowuseeme/cli.py`

**Rastreabilidade:** BUG-D

---

### AD-14 — Auto-sessão modo B com disparo por gate do board

**Problema:** Após a aprovação de um gate no board, o próximo agente precisava ser despachado de forma atômica, sem condição de corrida entre múltiplos processos.

**Decisão:**
- Arquivo: `src/nowuseeme/auto_session.py`
- **Reserva atômica**: `reserve()` usa `store.write()`, que executa `BEGIN IMMEDIATE` (`Store.write()` em `store.py`); verifica demanda bloqueada e quota global dentro da mesma transação antes de inserir em `auto_sessions`. A coluna `token` recebe string vazia.
- **Claim exato do worker**: `dispatch()` abre nova conexão independente no thread worker e executa `UPDATE auto_sessions SET status='running' WHERE id=? AND demand_id=? AND agent=? AND status='reserved'`; se `rowcount=0`, não executa o agente.
- **Release em finally**: `release(db, token)` chamado em bloco `finally` do worker (`dispatch()` em `auto_session.py`), garantindo status `done` ou `failed` mesmo em exceção.
- **Token/segredo por stdin**: `_default_runner()` em `auto_session.py` gera `session_secret` via `secrets.token_urlsafe()` e o passa a `hermes.run_agent(..., auto_session_id=session_id, session_secret=*** Em `adapters/hermes.py`, `run_agent()` entrega o segredo ao processo filho por **stdin** (`runner(cmd, input=session_secret, text=True, ...)`, pipe privado apenas para esse filho); o segredo nunca entra em `argv` (`cmd`), nunca entra no ambiente compartilhado (`env` carrega apenas `NUSM_AGENT`, `NUSM_DEMAND` e `NUSM_AUTO_SESSION_ID`) e nunca é persistido no banco (`auto_sessions.token` fica vazio).
- Quota global padrão: 3 sessões concorrentes (`DEFAULT_MAX_CONCURRENT`)
- **Migração M-06** (`_UPGRADES[8]` em `store.py`): `CREATE TABLE auto_sessions(id, demand_id, agent, token, status CHECK('reserved','running','done','failed'), triggered_by_gate, created_at, finished_at)`

**Correção v3:** a v2 afirmava incorretamente que o `session_secret` não passava por stdin; o código no HEAD o entrega por stdin, como descrito acima.

**Arquivos afetados:** `src/nowuseeme/auto_session.py`, `src/nowuseeme/adapters/hermes.py`, `src/nowuseeme/store.py` (_UPGRADES[8]), `src/nowuseeme/board.py`

**Rastreabilidade:** AC-09

---

### AD-15 — Oportunidades de aprendizado por ciclo

**Problema:** Sem mecanismo formal de captura de lições aprendidas ao final de cada ciclo.

**Decisão:**
- Evidence kind `learning_opportunities`; exclusivo ao `manager-agent` (`EVIDENCE_ROLES['learning_opportunities']` em `service.py`).
- **`parse_learning(text)`** (`report.py`): valida JSON `{went_well: list[str], went_badly: list[str], recommendations: list[str]}`; listas não vazias de strings não vazias; rejeita com `Refused(invalid)` se inválido.
- Renderizado no relatório: seção Markdown `## Learning opportunities` em `render_markdown()` com 3 subseções ou `—` se ausente; bloco HTML `Oportunidades de aprendizado` em `render_html()` (pt-BR); exportado em `docs_export.py`.
- Guia para o manager-agent: `souls/manager-agent.md`, `skills/manager/SKILL.md`, `context.py` (next-step em ready_for_merge).

**Divergência corrigida (v1 → v2):** A v1 não definia a interface de validação; a implementação real usa `parse_learning()` sobre o campo `data` do evidence (armazenado como JSON comprimido com zlib).

**Arquivos afetados:** `src/nowuseeme/report.py`, `src/nowuseeme/service.py`, `src/nowuseeme/mcp_server.py`

**Rastreabilidade:** AC-19

---

### AD-16 — Ciclos históricos, `is_kit_cycle` e sidecar `.sha256`

**Problema:** Sem histórico de ciclos reais executados nem mecanismo para distinguir ciclos do próprio kit dos ciclos de projetos externos.

**Decisão:**

**Migração M-04 / M-05 (ambas em `_UPGRADES[10]` em `store.py`):**
- M-05: `ALTER TABLE demands ADD COLUMN is_kit_cycle INTEGER NOT NULL DEFAULT 0`; `is_kit_root()` em `store.py` detecta o repositório do kit por `src/nowuseeme/schema.sql`; `Service.open_demand()` em `service.py` marca automaticamente; backfill em `Store.migrate()` (`store.py`).
- M-04: `CREATE TABLE cycle_snapshots(id, demand_id, created_at, prd_md, trd_md, report_html, decisions_json)` + índice.
- Snapshot gerado em `ready_for_merge` na mesma transação via `_snapshot_row()` em `Service.advance_phase()` (`service.py`).
- Histórico exportado: `export_history()` em `docs_export.py` grava `docs/now-u-see-me/history/<demand_id>/` (prd.md, trd.md, report.html, decisions.json); CLI `export-history`.
- `kit_history()` em `report.py` filtra `is_kit_cycle=1` com LEFT JOIN `cycle_snapshots`.

**Versionamento do schema:** `Store.schema_version()` em `store.py` lê `SELECT value FROM meta WHERE key='schema_version'`. **Não** usa `PRAGMA user_version`.

**Sidecar `.sha256`:** `Store.migrate()` em `store.py` grava, após cada backup pré-migração, `<backup>.db.sha256` com o SHA-256 do arquivo (calculado por `_sha_file()`); `restore()` em `backup.py` exige o sidecar e verifica integridade antes de restaurar.

**Divergências corrigidas (v1 → v2):**
1. `is_kit_cycle` está em `_UPGRADES[10]` junto com `cycle_snapshots`, não em `_UPGRADES[2]` ou M-02 separado.
2. O versionamento usa `meta.schema_version`, não `PRAGMA user_version` como citado na v1.
3. O sidecar `.sha256` foi adicionado na correção do commit d7a912c (depois do commit inicial 511d7d6).

**Arquivos afetados:** `src/nowuseeme/store.py`, `src/nowuseeme/service.py`, `src/nowuseeme/backup.py`, `src/nowuseeme/docs_export.py`, `src/nowuseeme/cli.py`

**Rastreabilidade:** AC-20

---

### AD-17 — Atlas por projeto (AC-10): armazenamento, exportação md + html + .drawio

**Problema:** Nenhum mecanismo para registrar e reutilizar regras de negócio e dependências técnicas entre demandas de um mesmo projeto.

**Decisão:**

**Migração M-07 (`_UPGRADES[9]` em `store.py`):**
- `atlas_rules(project_id TEXT NOT NULL, rule_id TEXT NOT NULL, text TEXT NOT NULL, source TEXT, demand_id TEXT, updated_at REAL, PRIMARY KEY(project_id, rule_id))`
- `atlas_tech(project_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, deps TEXT DEFAULT '[]', last_seen_sha TEXT, demand_id TEXT, updated_at REAL, PRIMARY KEY(project_id, name))`
- Dois índices por `demand_id`.

**Armazenamento:** `Service.save_atlas()` (`service.py`) faz upsert por `project_id`; preserva entradas ausentes como divergências; grava documento pt-BR por demanda. Chave primária por `(project_id, rule_id/name)` garante reuso entre demandas.

**Exportação:**
- `render_atlas_markdown()`: tabela md por atlas kind, em pt-BR, com mascaramento via `mask()`.
- `render_doc_html()`: HTML autocontido, sem CDN.
- `render_atlas_drawio()` (`docs_export.py`): formato `mxfile/mxGraphModel` XML válido; uma caixa por entrada (título + descrição); layout em grade configurável; sem dependências externas; título pt-BR por atlas kind.
- `export()` (`docs_export.py`): gera `atlas_rules.md`, `atlas_rules.html`, `atlas_rules.drawio`, `atlas_tech.md`, `atlas_tech.html`, `atlas_tech.drawio` por demanda e por projeto (reuso quando a demanda não tem documento próprio).

**Mascaramento:** `Service._atlas_normalize()` (`service.py`) mascara `text/rule_id/source/name/kind/deps` antes do armazenamento; `render_atlas_markdown()` e `context.build()` (`context.py`) mascaram linhas legadas não mascaradas.

**Contexto:** `context.build()` popula `project.atlas` via `project_id`.

**Arquivos afetados:** `src/nowuseeme/docs_export.py`, `src/nowuseeme/service.py`, `src/nowuseeme/store.py`, `src/nowuseeme/context.py`, `src/nowuseeme/mcp_server.py`

**Rastreabilidade:** AC-10

---

### AD-18 — Endurecimento de segurança (AC-12): triagem, modelo de ameaça, mascaramento

**Problema:** Achados de segurança eram registrados sem política de severidade, sem modelo de ameaça versionado e sem mascaramento de segredos no banco.

**Decisão:**

**Migração M-08 e M-09 (`_UPGRADES[11]` em `store.py`):**
- `threat_models(id, demand_id, version, content, sha256, author, created_at; UNIQUE(demand_id, version))`
- `security_findings(id, demand_id, card_id, kind CHECK('secret','injection','authz','dependency','other'), severity CHECK('critical','high','medium','low'), status CHECK('open','resolved','false_positive','accepted','redacted'), location, detail, acceptance_by, acceptance_note, evidence_id, created_by, created_at, updated_at)`

**Política de severidade:**
- Mover card `security → qa`: `Service.move_card()` em `service.py` recusa se há achado `open` de severidade `critical` ou `high` para o card ou com `card_id IS NULL` (`security_finding_open`).
- `medium/low`: não bloqueiam o card.

**Scanner mascarado:** `find_secret_spans()` em `redact.py` retorna `pattern + offset + masked_excerpt`; fingerprint `sha256[:16]`; output CLI mascarado; `scan_text()` em `security.py` gera `pattern/severity/path/line/column/fingerprint/redacted`.

**Modelo de ameaça:** `Service.save_threat_model()` (`service.py`): versionado por demanda, mascarado; kind=`threat` em pt-BR; `context.build()` expõe `project.threat_model`; MCP `nusm_save_threat_model`.

**Mascaramento de atlas:** `Service._atlas_normalize()` mascara campos sensíveis antes do armazenamento; `render_atlas_markdown()` e `context.build()` mascaram linhas legadas (FINDING-M16 resolvido).

**Documentação:** `docs/security/irreversible-actions.md`, `secret-scanning-triage.md`, `severity-policy.md`, `threat-model.md` (todos em pt-BR).

**Arquivos afetados:** `src/nowuseeme/security.py`, `src/nowuseeme/redact.py`, `src/nowuseeme/service.py`, `src/nowuseeme/store.py`, `src/nowuseeme/context.py`, `src/nowuseeme/mcp_server.py`, `docs/security/*.md`

**Rastreabilidade:** AC-12

---

### AD-19 — FINDING-M17: aceite de achados críticos/altos exige operador

**Problema:** O aceite de achados `critical` ou `high` aceitava `accepted_by` em texto livre preenchido pelo `security-agent`, permitindo auto-aceite sem supervisão do operador.

**Decisão:**
- `Service.triage_finding()` em `service.py`: ao aceitar um achado, se `security.severity_blocks(severity)` for verdadeiro:
  1. Exige `actor == "operator"`, senão `Refused(operator_required)`.
  2. Exige `accepted_by` identificando operador (valor `"operator"`, `"operador"` ou prefixos `operator `/`operator(`/`operator:`/`operator-` e equivalentes em `operador`), senão `Refused(operator_required)` com mensagem `"{severity} finding acceptance requires accepted_by=operator"`.
  3. A recusa ocorre antes de qualquer escrita no banco (linha permanece `open`, `acceptance_by=NULL`).
- `medium/low`: security-agent ou operador podem aceitar sem restrição adicional.
- Bloqueio `security → qa` permanece intacto em `Service.move_card()` (`service.py`): achado `open critical/high` impede o avanço.

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/security.py`, `docs/security/severity-policy.md`

**Rastreabilidade:** AC-12, FINDING-M17

---

### AD-20 — Métricas de relatório (CARD-METRICS-A) [implementado — commits 1368d66, 6f71103]

**Card:** `tas_53525b7ea053` (DONE). Implementação toda em `report.py` + `tests/test_report_metrics.py`; **sem alteração de schema** (SCHEMA_VERSION e `schema.sql` inalterados nesses commits).

**Decisão implementada:**
- `compute_metrics(store, demand_id)` em `report.py` (exposto por `compute()`) calcula: DORA adaptado (5 métricas; produção fora do alcance, nunca zero), SPACE adaptado (5 dimensões; dimensão sem instrumentação aparece como `—`), percentis lineares p50/p80/p90/p95 (`_percentile()`/`_percentiles_for()`), tendência diária UTC e 7d vs 7d anteriores, autonomia (toques/intervenções), estimativa P/M/G × realizado, previsto pelo scout (`scout_forecast`) × diff real (`diff_stat`), diagnóstico de cauda de lead time; glossário com fórmula e tooltip em `GLOSSARY`.
- **Sem schema novo**: faixas de expectativa, denylist e metas de estimativa ficam na tabela `meta` existente — chaves `metrics.expectation_bands` (`BANDS_META_KEY`, `get_expectation_bands`/`set_expectation_bands`), `metrics.denylist` (`DENYLIST_META_KEY`, `get_metrics_denylist`/`set_metrics_denylist`) e `metrics.estimate_targets_s` (`ESTIMATE_TARGETS_META_KEY`, `get_estimate_targets`/`set_estimate_targets`), lidas/gravadas por `_meta_get()`/`_meta_set()`.
- **Validação (commit 6f71103):** `_is_finite_number()` rejeita `bool`, `NaN` e `±Infinity` em faixas e metas; limites `MAX_BAND_ENTRIES=100`, `MAX_DENYLIST_ENTRIES=200`, `MAX_DENYLIST_TOKEN_LEN=4096`; `_denylist_match()` usa prefixos explícitos (`demand:`, `project:`/`project_id:`, `root:`/`project_root:`, `name:`/`project_name:`) e token sem prefixo não casa nome de projeto.
- **Exclusão de boards de teste:** `_exclusion_info()` combina `is_kit_cycle` e denylist; `_scope_demands()` filtra demandas excluídas dos agregados.
- **Project root redigido:** `_redacted_root_label()` devolve `denylist:project_root:#<sha256[:12]>`; o caminho local bruto nunca aparece em `excluded_reasons`, Markdown ou HTML.
- **Renderização:** `render_markdown()` e `render_html()` (HTML autocontido, sem CDN); sem dado → `—` nomeando a instrumentação ausente; zero estimativa por LLM.

**Arquivos afetados:** `src/nowuseeme/report.py`, `tests/test_report_metrics.py`

**Rastreabilidade:** AC-05 (testes), parity #91 #93 #94 #97 #98 #99 #101 #102 #104 #107 #112

---

### AD-21 — Watchdog de fila humana e notificação com recibo (CARD-NOTIFY) [implementado — commit fb69651]

**Card:** `tas_7df7dc368bc2` (DONE).

**Decisão implementada:** novo módulo `src/nowuseeme/notify.py`:
- `scan_pending(store, now_ts, sla_hours=8.0)` detecta pendências do operador com SLA estrito `> sla_hours` (padrão 8h, configurável; `DEFAULT_SLA_HOURS`); `run_watchdog()` agrupa em lotes ≤3 (`DEFAULT_BATCH_SIZE=3`); `send_notification()` grava recibo durável + outbox (`CHANNELS=('outbox',)`) + mensagem system; `acknowledge()` é idempotente via `COALESCE(acknowledged_at)`; `list_notifications()` lista recibos.
- Deduplicação determinística: id `ntf_` derivado de uuid5 de `kind:ref`, garantido pelo índice único `ix_notifications_item(item_kind, item_ref)` + `ON CONFLICT DO NOTHING`; `item_ref` carrega id de transição e versão de documento (reentrada de gate, rebloqueio e nova versão de documento geram novo lembrete).
- Schema **v12** (`_UPGRADES[12]` em `store.py`; tabela `notifications` em `schema.sql`); `apply.TABLES` e `DEMAND_TABLES` em `service.py` incluem `notifications`.
- CLI: `notify`, `notify-list`, `notify-ack` em `cli.py`. Testes em `tests/test_notify.py`.

**Arquivos afetados:** `src/nowuseeme/notify.py` (novo), `src/nowuseeme/store.py`, `src/nowuseeme/schema.sql`, `src/nowuseeme/service.py`, `src/nowuseeme/apply.py`, `src/nowuseeme/cli.py`, `tests/test_notify.py`

**Rastreabilidade:** parity #51 #81

---

### AD-22 — Dispatcher TTL/retry/unlock auditado/doctor MR (CARD-FLOW-OPS) [implementado — commit 0fa3767]

**Card:** `tas_af8d7e7f2100` (DONE).

**Decisão implementada:**
- Novo módulo `src/nowuseeme/dispatcher.py`: dispatcher com claim TTL (`CLAIM_TTL=300`), tentativas (`MAX_ATTEMPTS=2`), cooldown (`COOLDOWN=60`) e promoção por pai; funções `enqueue()`, `get()`, `list_items()`, `reclaim_expired()`, `claim()`, `complete()` (recusa dono expirado/outro; promove pai `waiting` → `queued` quando os filhos estão `done`), `fail()` (esgota tentativas → `gave_up`; rate limit → cooldown) e `requeue()`.
- Destravamento auditado de card parado (#79): `Service.unlock_card()`, `Service.retry_card()` (devolve security/qa/validation → dev, reabre critérios verificados, reseta itens do dispatcher) e `Service.verify_card()` (somente leitura + auditoria) em `service.py`; limite `CARD_TOUCH_LIMIT=3`; auditoria na tabela `card_audits`; CLI `unlock`, `retry`, `verify`; MCP `nusm_unlock_card`, `nusm_retry_card`, `nusm_verify_card`.
- Doctor (#82): `_check_stuck_merged()` em `doctor.py` detecta card parado cujo branch/MR já mergeou (`_gh_merged()` + `_branch_merged()`, com fallback `git merge-base --is-ancestor`), integrado a `run()`.
- Schema **v13** (`_UPGRADES[13]` em `store.py`: `dispatcher_items` + `card_audits`; idêntico em `schema.sql`); `apply.TABLES`/`KIND_TABLES` incluem as tabelas novas; `DEMAND_TABLES` em `service.py` ainda omite `dispatcher_items`/`card_audits` (achado L39 low, não bloqueante).
- Testes em `tests/test_flow_ops.py`.

**Arquivos afetados:** `src/nowuseeme/dispatcher.py` (novo), `src/nowuseeme/store.py`, `src/nowuseeme/schema.sql`, `src/nowuseeme/service.py`, `src/nowuseeme/apply.py`, `src/nowuseeme/doctor.py`, `src/nowuseeme/cli.py`, `src/nowuseeme/mcp_server.py`, `tests/test_flow_ops.py`

**Rastreabilidade:** parity #77 #79 #82

---

### AD-23 — Página de saúde e export de AGENTS.md (CARD-HEALTH-DOCS) [implementado — commit 4970f20]

**Card:** `tas_b7293d5b2464` (DONE).

**Decisão implementada:**
- Página de saúde (#103): `compute_project_health(store, project_id=None)` e `render_health_html()` em `report.py` cobrem os três recortes — por iniciativa/demanda, por membro e global (`project_id=None` agrega todos os projetos); `export_health()` em `docs_export.py` grava `docs/now-u-see-me/health.html`; CLI `health`.
- Export `AGENTS.md` (#65): `export_agents_md(store, project_id, project_root, check=False)` em `docs_export.py` gera de forma determinística o bloco entre `<!-- BEGIN: nowuseeme-project-context -->` e `<!-- END: nowuseeme-project-context -->` (contexto do projeto: demandas, contagem do atlas, comandos), preservando o restante do arquivo; `check=True` acusa conteúdo desatualizado; CLI `export-agents-md`.
- Somente leitura de métricas; sem alteração de schema. Testes em `tests/test_health.py`.

**Arquivos afetados:** `src/nowuseeme/report.py`, `src/nowuseeme/docs_export.py`, `src/nowuseeme/cli.py`, `tests/test_health.py`

**Rastreabilidade:** parity #103 #65

---

### AD-24 — README quickstart e capacidades do Codex (CARD-README-CODEX) [implementado — commit 277e3f9]

**Card:** `tas_5e3dca7d6db4` (DONE).

**Decisão implementada:**
- `README.md`: seções Quickstart, Troubleshooting e FAQ adicionadas (#189).
- `adapters/codex.py`: `CAPABILITIES` preenchido — `isolated_windows=degraded`, `event_hooks=degraded`, `headless=degraded`, `quota_reading=absent`, `thread_mentions=degraded`, `model_per_role=absent`; `CAPABILITY_NOTES` registra nota e URL da documentação pública do Codex CLI por capacidade (#160). Codex CLI não está instalado na máquina de avaliação; nada é verificado em runtime.
- `tests/test_adapters_sim.py` atualizado. Sem alteração de schema.

**Arquivos afetados:** `README.md`, `src/nowuseeme/adapters/codex.py`, `tests/test_adapters_sim.py`

**Rastreabilidade:** parity #189 #160

---

## 3. Esquema do Banco de Dados — Histórico de Migrações

O versionamento usa `meta.schema_version` (tabela `meta(key, value)`), lido via `Store.schema_version()` em `store.py` (`SELECT value FROM meta WHERE key='schema_version'`). **Nunca** `PRAGMA user_version`.

Antes de cada migração em banco com dados, `Store.migrate()` cria um backup em `{NUSM_HOME}/backups/` com sidecar `.sha256` (`_sha_file()`) para verificação de integridade. `restore()` em `backup.py` exige o sidecar.

| Versão | _UPGRADES | Conteúdo | AD / Card |
|---|---|---|---|
| v1 | schema.sql | Tabelas base: projects, demands, phases, cards, documents, evidence, decisions, criteria, meta, claims, applied, messages | — |
| v2 | 2 | demands.risk_flags, decisions.doc_version, evidence.author, applied.result, índice único ux_decisions_message | — |
| v3 | 3 | cards.is_evaluation | AD-01 |
| v4 | 4 | cards.blocked | AD-07 |
| v5 | 5 | demands.wip_limit INT DEFAULT 3 | AD-08 / M-02 |
| v6 | 6 | card_deps(card_id, depends_on) | AD-08 / M-03 |
| v7 | 7 | board_sessions(session_id, operator_id, port, token, pid, started_at) | AD-04 / M-01 |
| v8 | 8 | auto_sessions(id, demand_id, agent, token, status CHECK, triggered_by_gate, created_at, finished_at) | AD-14 / M-06 |
| v9 | 9 | atlas_rules(project_id, rule_id, text, source, demand_id, updated_at) + atlas_tech(project_id, name, kind, deps, last_seen_sha, demand_id, updated_at) | AD-17 / M-07 |
| v10 | 10 | demands.is_kit_cycle + cycle_snapshots(id, demand_id, created_at, prd_md, trd_md, report_html, decisions_json) | AD-16 / M-04 + M-05 |
| v11 | 11 | threat_models(id, demand_id, version, content, sha256, author) + security_findings(id, demand_id, card_id, kind, severity, status, ...) | AD-18 / M-08 + M-09 |
| v12 | 12 | notifications(id, demand_id, item_kind CHECK('pending_gate','blocked_card','operator_mention'), item_ref, channel, sent_at, acknowledged_at, batch_id) + índice único ix_notifications_item(item_kind, item_ref) | AD-21 / CARD-NOTIFY |
| v13 | 13 | dispatcher_items(id, demand_id, card_id, parent_id, status CHECK('waiting','queued','claimed','done','gave_up'), attempts, max_attempts, cooldown, available_at, claim_ttl, claimed_by, claimed_at, claim_expires_at, last_error, created_at, updated_at) + card_audits(id, demand_id, card_id, action CHECK('unlock','retry','verify'), actor, reason, detail, created_at) | AD-22 / CARD-FLOW-OPS |

**Notas de reversibilidade:**
- v7-v13: backup pré-migração com sidecar `.sha256` permite restauração via `backup.restore()`.
- Reverter schema: `DROP` das tabelas adicionadas + restaurar backup + reabrir `Store` para reaplicar.
- Nenhum `DOWN` explícito: reversão por restauração de backup (padrão da classe).

---

## 4. Rastreabilidade com Critérios de Aceite

| AC | AD | Card | Status |
|---|---|---|---|
| AC-01 | AD-01 | tas_e41cfb9283ef | DONE |
| AC-02 | AD-02, AD-12 | tas_0dcb86a308a6 | DONE |
| AC-03 | AD-13 | tas_d4b059ac5757 | DONE |
| AC-04 | — | tas_2aea4131a232 | planned (aguarda cards pendentes) |
| AC-05 | AD-09 | tas_a0a3b5671443 | DONE |
| AC-06 | AD-08, AD-16, AD-17, AD-18 | vários | DONE |
| AC-07 | AD-11 | tas_c0dd51f3f938 | DONE |
| AC-08 | AD-09 | tas_a0a3b5671443 | DONE |
| AC-09 | AD-14 | tas_d2690d1c0263 | DONE |
| AC-10 | AD-17 | tas_3d4bdc71f554 (md+html), tas_a282d4f2dc2a (.drawio) | md+html+drawio DONE (5c88d34) |
| AC-11 | AD-10 | tas_e739c34ab793 | DONE |
| AC-12 | AD-18, AD-19 | tas_1ff6d961a0a5, tas_78999230b94e | DONE |
| AC-13 | AD-05 | tas_cc357d87f8fd | DONE |
| AC-14 | AD-06 | tas_2a6361ad2093 | DONE |
| AC-15 | AD-07 | tas_76b8b50dd174 | DONE |
| AC-16 | AD-08 | tas_027283d7c2de | DONE |
| AC-17 | AD-03 | tas_78c4389d272c | DONE |
| AC-18 | AD-04 | tas_c4cd5ae4ddf4 | DONE |
| AC-19 | AD-15 | tas_62b56494e1b4 | DONE |
| AC-20 | AD-16 | tas_0fe4f8e7ad34 | DONE |

**Métricas/parity implementadas (commits):** AD-20/#91 #93 #94 #97 #98 #99 #101 #102 #104 #107 #112 → CARD-METRICS-A (1368d66, 6f71103); AD-21/#51 #81 → CARD-NOTIFY (fb69651); AD-22/#77 #79 #82 → CARD-FLOW-OPS (0fa3767); AD-23/#103 #65 → CARD-HEALTH-DOCS (4970f20); AD-24/#189 #160 → CARD-README-CODEX (277e3f9).

---

## 5. Componentes implementados no HEAD (b974334)

```
src/nowuseeme/
  auto_session.py          AD-14: reserva/dispatch/release atômicos; token por stdin
  backup.py                AD-16: restore com verificação de sidecar .sha256
  board.py                 AD-04: multi-sessão, /api/sessions, isolamento
  cli.py                   AD-07, AD-11, AD-13, AD-16, AD-21, AD-22, AD-23: CLI completo
  context.py               AD-02, AD-17, AD-18: skills, atlas, threat_model
  dispatcher.py            AD-22: dispatcher TTL/retry/cooldown/promoção por pai
  doctor.py                AD-11, AD-22: --fix, --json, exit codes, checagem de MR mergeado
  docs_export.py           AD-05, AD-17, AD-23: HTML, atlas md+html+drawio, health.html, AGENTS.md
  hook_client.py           AD-03: auto-start daemon
  hook_daemon.py           AD-03: HTTP 18766, WAL, idle timeout
  mcp_server.py            todos os ADs: ferramentas MCP (inclui unlock/retry/verify)
  notify.py                AD-21: watchdog de fila humana + recibo durável
  redact.py                AD-18: find_secret_spans, mascaramento
  report.py                AD-15, AD-20, AD-23: learning, métricas, health
  security.py              AD-18, AD-19: severity_blocks, scanner, triagem
  service.py               AD-04..AD-22: lógica de negócio central
  skills_router.py         AD-02: route(role, card_type)
  store.py                 v1-v13: migrações, store.write() (BEGIN IMMEDIATE)
  profiles/souls/*.md      AD-01: 9 SOULs como arquivos
  skills/*/SKILL.md        AD-12: skills por papel
  adapters/hermes.py       AD-09: adapter Hermes; session_secret por stdin
  adapters/claude_code.py  AD-09: adapter Claude Code
  adapters/codex.py        AD-09, AD-24: capacidades em CAPABILITIES
```

---

## 6. Achados abertos (não bloqueantes)

| ID | Descrição | Severidade | Decisão |
|---|---|---|---|
| FINDING-L13 | `report.py` `_latest_learning` sem `TypeError` para blob corrompido | low | follow-up |
| FINDING-L14 | itens de aprendizado podem conter newlines (HTML escaped, md não) | low | follow-up |
| FINDING-L15 | newline injection em markdown de regras do atlas | low | follow-up |
| FINDING-L16 | schema v9/v10/v11 sem entrada DOWN explícita | low | padrão da classe |
| FINDING-L17 | sem bounds de tamanho/quantidade em entradas do atlas | low | follow-up |
| FINDING-L19-L25 | achados de ciclos históricos (evd_23953ef4ea89) | low | non-blocking |
| FINDING-L26 | save_threat_model: versão max+1 fora da transação (race condition rara) | low | follow-up |
| FINDING-L27 | bloqueio de security→qa escopado ao card_id fornecido | low | follow-up |
| FINDING-L28 | triagem redacted/false_positive limpa bloqueio critical/high sem nota do operador | low | intencional na triagem de segredo |