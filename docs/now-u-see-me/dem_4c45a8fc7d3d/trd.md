<!-- nowuseeme: kind=trd version=2 sha256=b9cfa6e2a306745eddfbe5f507158699411011ac898e37528392bfa9373a2ff2 -->
# TRD — Plano de Implementação v1.0 (versão 2)

**Demanda:** dem_4c45a8fc7d3d  
**Versão do TRD:** 2  
**SHA de referência:** 5c88d34816beebfeac4eff1ad1e6fc7930a9af7c  
**Data:** 2026-12-28  
**Trilha:** standard  
**Autor:** architect-agent  

---

## 1. Objetivo

Este documento reconcilia o TRD v1 com a implementação real no branch `nusm/dem_4c45a8fc7d3d` ao SHA 5c88d34. As principais divergências corrigidas são:

- **AD-04 / M-01**: tabela `board_sessions` criada via `CREATE TABLE` em `_UPGRADES[7]` (não `ALTER TABLE` como descrito na v1); endpoint `/api/sessions` retorna `session_id, operator_id, port, pid, started_at`.
- **AD-14**: reserva atômica via `store.write()` (que executa `BEGIN IMMEDIATE`), claim exato do worker (`UPDATE WHERE id=? AND demand_id=? AND agent=? AND status='reserved'`), `release()` em bloco `finally`.
- **AD-15**: `parse_learning()` em `report.py` valida o JSON do evidence de kind `learning_opportunities`; exclusivo ao `manager-agent`.
- **AD-16**: `is_kit_cycle` está em `_UPGRADES[10]` (junto com `cycle_snapshots`); versionamento via `meta.schema_version` (não `PRAGMA user_version`); backup pré-migração grava sidecar `.sha256`.
- **AD-17 (novo)**: atlas AC-10 armazena em `_UPGRADES[9]`; exportação md + html + `.drawio` via `render_atlas_drawio()`.
- **AD-18 (novo)**: endurecimento AC-12; schema v11 com `threat_models` e `security_findings`.
- **AD-19 (novo)**: FINDING-M17; aceite de achados críticos/altos exige `actor=operator`.
- **AD-20 a AD-24 (planejados)**: ADs para os cards ainda não implementados (CARD-METRICS-A, CARD-NOTIFY, CARD-FLOW-OPS, CARD-HEALTH-DOCS, CARD-README-CODEX).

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
- **Migração M-01** (`_UPGRADES[7]`): `CREATE TABLE board_sessions(session_id TEXT PRIMARY KEY, operator_id TEXT NOT NULL DEFAULT 'default', port INTEGER UNIQUE NOT NULL, token TEXT NOT NULL, pid INTEGER NOT NULL, started_at REAL NOT NULL)`
- `board.py`: filtro `session_id` em todas as consultas; `GET /api/sessions` retorna `session_id, operator_id, port, pid, started_at` (board.py:468-472)
- `operator_id` lido de `NUSM_OPERATOR` env (padrão: `'default'`)
- Teste de isolamento: `tests/test_board_isolation.py`

**Divergência corrigida (v1 → v2):** A v1 descrevia `ALTER TABLE board_sessions ADD operator_id` e `port INTEGER UNIQUE`; a implementação real é uma `CREATE TABLE` completa em `_UPGRADES[7]` (store.py:30-38).

**Arquivos afetados:** `src/nowuseeme/board.py`, `src/nowuseeme/store.py` (_UPGRADES[7])

**Rastreabilidade:** AC-18

---

### AD-05 — Exportação HTML para documentos

**Problema:** Documentos (PRD, TRD, resumo, relatório) existiam apenas como Markdown; nenhuma visualização HTML autocontida disponível.

**Decisão:** `docs_export.py`: `render_doc_html(kind, content) -> str`; CSS inline, sem CDN, sem dependências externas; `export()` gera `prd.html`, `trd.html`, `summary.html` ao lado dos `.md`; mesmo padrão de `report.py:render_html()`.

**Arquivos afetados:** `src/nowuseeme/docs_export.py`

**Rastreabilidade:** AC-13

---

### AD-06 — Gate `plan_review` ativo por padrão

**Problema:** Reversão de design #36 (msg 242 do operador) reinclui o gate `plan_review` entre planejamento e execução.

**Decisão:** `flows/default.json`: adiciona `"plan_review"` ao array de gates; `service.move_card()`: recusa moves para `dev` enquanto o gate estiver pendente (`GATE_PENDING`); `nusm_decide(gate="plan_review")` obrigatório.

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
- **Migração M-02** (`_UPGRADES[5]`): `ALTER TABLE demands ADD COLUMN wip_limit INTEGER NOT NULL DEFAULT 3`
- **Migração M-03** (`_UPGRADES[6]`): `CREATE TABLE card_deps(card_id, depends_on, PRIMARY KEY(card_id, depends_on))`
- Global: `{NUSM_HOME}/config.json` com `{"global_wip_limit": 10}`
- `service.move_card(to_column="dev")`: conta cards em dev ≥ wip_limit → `Refused(WIP_LIMIT_REACHED)`
- `nusm_context` retorna cards planejados sem dependências não satisfeitas

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/store.py`

**Rastreabilidade:** AC-16

---

### AD-09 — Adapters Claude Code e Codex

**Problema:** Sem adapters formalizados, a instalação em Claude Code e Codex era manual e não determinística.

**Decisão:**
- `adapters/claude_code.py`: `install=AGENTS.md`; capacidades: `{isolated_windows: degraded, event_hooks: degraded, headless: degraded, quota_reading: absent, model_per_role: absent}`
- `adapters/codex.py`: capacidades avaliadas pelo scout (card CARD-README-CODEX em andamento)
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

**Decisão:** Apenas `manager-agent`; apenas fases abertas; entrada no journal `{type: restart_phase, from, actor, ts}`; MCP tool + comando CLI + testes de rollback.

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/mcp_server.py`, `src/nowuseeme/cli.py`

**Rastreabilidade:** BUG-D

---

### AD-14 — Auto-sessão modo B com disparo por gate do board

**Problema:** Após a aprovação de um gate no board, o próximo agente precisava ser despachado de forma atômica, sem condição de corrida entre múltiplos processos.

**Decisão:**
- Arquivo: `src/nowuseeme/auto_session.py`
- **Reserva atômica**: `reserve()` usa `store.write()` que executa `BEGIN IMMEDIATE` (store.py:168); verifica demanda bloqueada e quota global dentro da mesma transação antes de inserir em `auto_sessions`.
- **Claim exato do worker**: `dispatch()` abre nova conexão independente no thread worker e executa `UPDATE auto_sessions SET status='running' WHERE id=? AND demand_id=? AND agent=? AND status='reserved'` (auto_session.py:154-156); se `rowcount=0`, não executa o agente.
- **Release em finally**: `release(db, token)` chamado em bloco `finally` do worker (auto_session.py:165-166), garantindo status `done` ou `failed` mesmo em exceção.
- **Token/segredo**: `session_secret` gerado via `secrets.token_urlsafe()` e passado ao `hermes.run_agent()` como credencial privada da sessão (auto_session.py:132); a coluna `token` em `auto_sessions` armazena string vazia (a credencial não persiste no banco).
- Quota global padrão: 3 sessões concorrentes (`DEFAULT_MAX_CONCURRENT`)
- **Migração M-06** (`_UPGRADES[8]`): `CREATE TABLE auto_sessions(id, demand_id, agent, token, status CHECK('reserved','running','done','failed'), triggered_by_gate, created_at, finished_at)`

**Divergência corrigida (v1 → v2):** A v1 descrevia token via stdin; a implementação passa `session_secret` como argumento para `hermes.run_agent()`, que gerencia o isolamento internamente.

**Arquivos afetados:** `src/nowuseeme/auto_session.py`, `src/nowuseeme/store.py` (_UPGRADES[8]), `src/nowuseeme/board.py`

**Rastreabilidade:** AC-09

---

### AD-15 — Oportunidades de aprendizado por ciclo

**Problema:** Sem mecanismo formal de captura de lições aprendidas ao final de cada ciclo.

**Decisão:**
- Evidence kind `learning_opportunities`; exclusivo ao `manager-agent` (`EVIDENCE_ROLES['learning_opportunities'] = {'manager-agent'}` em service.py:42).
- **`parse_learning(text)`** (report.py:22-33): valida JSON `{went_well: list[str], went_badly: list[str], recommendations: list[str]}`; listas não vazias de strings não vazias; rejeita com `Refused(invalid)` se inválido.
- Renderizado no relatório: seção Markdown `## Learning opportunities` com 3 subseções ou `—` se ausente (report.py:153-159); HTML `Oportunidades de aprendizado` em pt-BR (report.py:226-231); exportado em `docs_export.py`.
- Guia para o manager-agent: `souls/manager-agent.md`, `skills/manager/SKILL.md`, `context.py` (next-step em ready_for_merge).

**Divergência corrigida (v1 → v2):** A v1 não definia a interface de validação; a implementação real usa `parse_learning()` sobre o campo `data` do evidence (armazenado como JSON comprimido com zlib).

**Arquivos afetados:** `src/nowuseeme/report.py`, `src/nowuseeme/service.py`, `src/nowuseeme/mcp_server.py`

**Rastreabilidade:** AC-19

---

### AD-16 — Ciclos históricos, `is_kit_cycle` e sidecar `.sha256`

**Problema:** Sem histórico de ciclos reais executados nem mecanismo para distinguir ciclos do próprio kit dos ciclos de projetos externos.

**Decisão:**

**Migração M-04 / M-05 (ambas em `_UPGRADES[10]`):**
- M-05: `ALTER TABLE demands ADD COLUMN is_kit_cycle INTEGER NOT NULL DEFAULT 0`; `is_kit_root()` detecta o repositório do kit por `src/nowuseeme/schema.sql` (store.py:125-133); `open_demand` marca automaticamente (service.py:147); backfill em migrate() (store.py:215-219).
- M-04: `CREATE TABLE cycle_snapshots(id, demand_id, created_at, prd_md, trd_md, report_html, decisions_json)` + índice.
- Snapshot gerado em `ready_for_merge` na mesma transação (service.py:376-385).
- Histórico exportado: `docs_export.export_history()` grava `docs/now-u-see-me/history/<demand_id>/` (prd.md, trd.md, report.html, decisions.json); CLI `export-history`.
- `report.kit_history()` filtra `is_kit_cycle=1` com LEFT JOIN `cycle_snapshots`.

**Versionamento do schema:** `meta.schema_version` via `SELECT value FROM meta WHERE key='schema_version'` (store.py:177-182). **Não** usa `PRAGMA user_version`.

**Sidecar `.sha256`:** após cada backup pré-migração, grava `<backup>.db.sha256` com SHA-256 do arquivo de backup (store.py:88-94, 199); `backup.restore()` exige o sidecar e verifica integridade antes de restaurar (backup.py:94-98).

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

**Migração M-07 (`_UPGRADES[9]`):**
- `atlas_rules(project_id TEXT NOT NULL, rule_id TEXT NOT NULL, text TEXT NOT NULL, source TEXT, demand_id TEXT, updated_at REAL, PRIMARY KEY(project_id, rule_id))`
- `atlas_tech(project_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, deps TEXT DEFAULT '[]', last_seen_sha TEXT, demand_id TEXT, updated_at REAL, PRIMARY KEY(project_id, name))`
- Dois índices por `demand_id`.

**Armazenamento:** `service.save_atlas()` (service.py:229-277) faz upsert por `project_id`; preserva entradas ausentes como divergências; grava documento pt-BR por demanda. Chave primária por `(project_id, rule_id/name)` garante reuso entre demandas.

**Exportação:**
- `render_atlas_markdown()`: tabela md por atlas kind, em pt-BR, com mascaramento via `mask()`.
- `render_doc_html()`: HTML autocontido, sem CDN.
- `render_atlas_drawio()` (docs_export.py:403-443): formato `mxfile/mxGraphModel` XML válido; uma caixa por entrada (título + descrição); layout em grade configurável; sem dependências externas; título pt-BR por atlas kind.
- `export()` (docs_export.py:446-495): gera `atlas_rules.md`, `atlas_rules.html`, `atlas_rules.drawio`, `atlas_tech.md`, `atlas_tech.html`, `atlas_tech.drawio` por demanda e por projeto (reuso quando a demanda não tem documento próprio).

**Mascaramento:** `_atlas_normalize()` (service.py:213-238) mascara `text/rule_id/source/name/kind/deps` antes do armazenamento; `render_atlas_markdown()` e `context.py:114-121` mascaram linhas legadas não mascaradas.

**Contexto:** `context.build()` popula `project.atlas` via `project_id` (context.py:104-116).

**Arquivos afetados:** `src/nowuseeme/docs_export.py`, `src/nowuseeme/service.py`, `src/nowuseeme/store.py`, `src/nowuseeme/context.py`, `src/nowuseeme/mcp_server.py`

**Rastreabilidade:** AC-10

---

### AD-18 — Endurecimento de segurança (AC-12): triagem, modelo de ameaça, mascaramento

**Problema:** Achados de segurança eram registrados sem política de severidade, sem modelo de ameaça versionado e sem mascaramento de segredos no banco.

**Decisão:**

**Migração M-08 e M-09 (`_UPGRADES[11]`):**
- `threat_models(id, demand_id, version, content, sha256, author, created_at; UNIQUE(demand_id, version))`
- `security_findings(id, demand_id, card_id, kind CHECK('secret','injection','authz','dependency','other'), severity CHECK('critical','high','medium','low'), status CHECK('open','resolved','false_positive','accepted','redacted'), location, detail, acceptance_by, acceptance_note, evidence_id, created_by, created_at, updated_at)`

**Política de severidade:**
- Mover card `security → qa`: recusa se há achado `open` de severidade `critical` ou `high` para o card ou com `card_id IS NULL` (service.py:596-608).
- `medium/low`: não bloqueiam o card.

**Scanner mascarado:** `redact.py:43-68` — `find_secret_spans()` retorna `pattern + offset + masked_excerpt`; fingerprint `sha256[:16]`; output CLI mascarado; `security.py:79-100` gera `pattern/severity/path/line/column/fingerprint/redacted`.

**Modelo de ameaça:** `service.save_threat_model()` (service.py:281-301): versionado por demanda, mascarado; kind=`threat` em pt-BR; `context.py:122-132` expõe `project.threat_model`; MCP `nusm_save_threat_model`.

**Mascaramento de atlas:** `_atlas_normalize()` mascara campos sensíveis antes do armazenamento; `render_atlas_markdown()` e `context.py` mascaram linhas legadas (FINDING-M16 resolvido).

**Documentação:** `docs/security/irreversible-actions.md`, `secret-scanning-triage.md`, `severity-policy.md`, `threat-model.md` (todos em pt-BR).

**Arquivos afetados:** `src/nowuseeme/security.py`, `src/nowuseeme/redact.py`, `src/nowuseeme/service.py`, `src/nowuseeme/store.py`, `src/nowuseeme/context.py`, `src/nowuseeme/mcp_server.py`, `docs/security/*.md`

**Rastreabilidade:** AC-12

---

### AD-19 — FINDING-M17: aceite de achados críticos/altos exige operador

**Problema:** O aceite de achados `critical` ou `high` aceitava `accepted_by` em texto livre preenchido pelo `security-agent`, permitindo auto-aceite sem supervisão do operador.

**Decisão:**
- `service.py:341-353`: ao aceitar um achado, se `severity_blocks(severity)` for verdadeiro:
  1. Exige `actor == "operator"`, senão `Refused(operator_required)`.
  2. Exige `accepted_by` identificando operador (valor `"operator"`, `"operador"` ou prefixo `"operator"` em lowercase), senão `Refused(operator_required)` com mensagem `"{severity} finding acceptance requires accepted_by=operator"`.
  3. A recusa ocorre antes de qualquer escrita no banco (linha permanece `open`, `acceptance_by=NULL`).
- `medium/low`: security-agent ou operador podem aceitar sem restrição adicional.
- Bloqueio `security → qa` permanece intacto (service.py:610-617): achado `open critical/high` impede o avanço.

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/security.py`, `docs/security/severity-policy.md`

**Rastreabilidade:** AC-12, FINDING-M17

---

### AD-20 — Métricas de relatório (CARD-METRICS-A) [a implementar]

**Escopo (card tas_53525b7ea053):** implementar em `report.py` as métricas ausentes: DORA adaptado (5 métricas), SPACE adaptado, percentis p50/p80/p90/p95 de cycle time, tendência diária/7d, autonomia (toques/intervenções), glossário com fórmula, faixas de expectativa calibráveis, diagnóstico de cauda de lead, exclusão de boards de teste (`is_kit_cycle` + denylist), estimativa×realizado, previsto pelo scout×diff real. Renderizar no `report.html`. Sem dado → `'—'` nomeando a instrumentação ausente.

**Restrição:** não tocar em `store.py`/`schema.sql` ao mesmo tempo que CARD-NOTIFY e CARD-FLOW-OPS se houver alteração de schema.

**Arquivos afetados:** `src/nowuseeme/report.py`, possivelmente `src/nowuseeme/store.py`, `src/nowuseeme/schema.sql`

**Rastreabilidade:** AC-05 (testes), parity #91 #93 #94 #97 #98 #99 #101 #102 #104 #107 #112

---

### AD-21 — Watchdog de fila humana e notificação com recibo (CARD-NOTIFY) [a implementar]

**Escopo (card tas_7df7dc368bc2):** watchdog que detecta pendências do operador > 8h, agrupa em lote ≤3 e não duplica lembrete (#51); notificação ao operador fora da sessão com recibo durável no banco (#81). Criar módulo `src/nowuseeme/notify.py`.

**Restrição:** serializar com CARD-METRICS-A e CARD-FLOW-OPS se houver alteração de schema.

**Arquivos afetados:** `src/nowuseeme/notify.py` (novo), possivelmente `src/nowuseeme/store.py`

**Rastreabilidade:** parity #51 #81

---

### AD-22 — Dispatcher TTL/retry/unlock auditado/doctor MR (CARD-FLOW-OPS) [a implementar]

**Escopo (card tas_af8d7e7f2100):** dispatcher com claim TTL/retry/cooldown/promoção por pai (#77); destravamento auditado de card parado via CLI/MCP (#79); doctor detecta card parado cujo MR já mergeou (#82).

**Restrição:** serializar com CARD-METRICS-A e CARD-NOTIFY se houver alteração de schema.

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/doctor.py`, `src/nowuseeme/cli.py`, `src/nowuseeme/mcp_server.py`

**Rastreabilidade:** parity #77 #79 #82

---

### AD-23 — Página de saúde e export de AGENTS.md (CARD-HEALTH-DOCS) [a implementar]

**Escopo (card tas_b7293d5b2464):** página HTML autocontida com saúde por iniciativa/membro/global (#103); export `AGENTS.md` de contexto do projeto gerado deterministicamente (#65). Apenas leitura de métricas; sem alteração de schema.

**Arquivos afetados:** `src/nowuseeme/docs_export.py`, `src/nowuseeme/adapters/claude_code.py`

**Rastreabilidade:** parity #103 #65

---

### AD-24 — README quickstart e capacidades do Codex (CARD-README-CODEX) [a implementar]

**Escopo (card tas_5e3dca7d6db4, em dev):** `README.md` com quickstart/troubleshooting/FAQ (#189); preencher capacidades em `adapters/codex.py` (isolated_windows, event_hooks, headless, quota_reading, model_per_role) com base em avaliação da documentação pública do Codex CLI, citando fonte/URL e SHA no evidence (#160).

**Restrição:** Codex CLI não está no PATH da máquina de CI; a avaliação é baseada em documentação pública.

**Arquivos afetados:** `README.md`, `src/nowuseeme/adapters/codex.py`, `tests/test_adapters_sim.py`

**Rastreabilidade:** parity #189 #160

---

## 3. Esquema do Banco de Dados — Histórico de Migrações

O versionamento usa `meta.schema_version` (tabela `meta(key, value)`), lido via `SELECT value FROM meta WHERE key='schema_version'` (store.py:177-182). **Nunca** `PRAGMA user_version`.

Antes de cada migração em banco com dados, um backup é criado em `{NUSM_HOME}/backups/` com sidecar `.sha256` para verificação de integridade (store.py:191-199). `backup.restore()` exige o sidecar (backup.py:94-98).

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

**Notas de reversibilidade:**
- v7-v11: backup pré-migração com sidecar `.sha256` permite restauração via `backup.restore()`.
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

**Métricas/parity pendentes:** parity #51 #65 #77 #79 #81 #82 #91–#94 #97–#99 #101 #102 #103 #104 #107 #112 #160 #172 #189 — cobertos pelos cards CARD-METRICS-A, CARD-NOTIFY, CARD-FLOW-OPS, CARD-HEALTH-DOCS, CARD-README-CODEX.

---

## 5. Componentes implementados no HEAD (5c88d34)

```
src/nowuseeme/
  auto_session.py          AD-14: reserva/dispatch/release atômicos
  backup.py                AD-16: restore com verificação de sidecar .sha256
  board.py                 AD-04: multi-sessão, /api/sessions, isolamento
  cli.py                   AD-07, AD-11, AD-13, AD-16: CLI completo
  context.py               AD-02, AD-17, AD-18: skills, atlas, threat_model
  doctor.py                AD-11: --fix, --json, exit codes
  docs_export.py           AD-05, AD-17: HTML, atlas md+html+drawio
  hook_client.py           AD-03: auto-start daemon
  hook_daemon.py           AD-03: HTTP 18766, WAL, idle timeout
  mcp_server.py            todos os ADs: 20+ ferramentas MCP
  redact.py                AD-18: find_secret_spans, mascaramento
  report.py                AD-15: parse_learning, render, kit_history
  security.py              AD-18, AD-19: severity_blocks, scanner, triagem
  service.py               AD-04..AD-19: lógica de negócio central
  skills_router.py         AD-02: route(role, card_type)
  store.py                 v1-v11: migrações, store.write() (BEGIN IMMEDIATE)
  profiles/souls/*.md      AD-01: 9 SOULs como arquivos
  skills/*/SKILL.md        AD-12: skills por papel
  adapters/hermes.py       AD-09: adapter Hermes
  adapters/claude_code.py  AD-09: adapter Claude Code
  adapters/codex.py        AD-24: capacidades TBD (em andamento)
```

---

## 6. Achados abertos (não bloqueantes)

| ID | Descrição | Severidade | Decisão |
|---|---|---|---|
| FINDING-L13 | report.py:43 `_latest_learning` sem `TypeError` para blob corrompido | low | follow-up |
| FINDING-L14 | itens de aprendizado podem conter newlines (HTML escaped, md não) | low | follow-up |
| FINDING-L15 | newline injection em markdown de regras do atlas | low | follow-up |
| FINDING-L16 | schema v9/v10/v11 sem entrada DOWN explícita | low | padrão da classe |
| FINDING-L17 | sem bounds de tamanho/quantidade em entradas do atlas | low | follow-up |
| FINDING-L19-L25 | achados de ciclos históricos (evd_23953ef4ea89) | low | non-blocking |
| FINDING-L26 | save_threat_model: versão max+1 fora da transação (race condition rara) | low | follow-up |
| FINDING-L27 | bloqueio de security→qa escopado ao card_id fornecido | low | follow-up |
| FINDING-L28 | triagem redacted/false_positive limpa bloqueio critical/high sem nota do operador | low | intencional na triagem de segredo |
