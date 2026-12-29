<!-- nowuseeme: kind=trd version=7 sha256=f217cac8ed0060eb91877381da94c72af585d97e40a50c5793ebee698c079579 -->
# TRD — Plano de Implementação v1.0 (versão 7)

**Demanda:** dem_4c45a8fc7d3d  
**Versão do TRD:** 7  
**SHA de referência:** efafc6084822e6b8ad0b1d9b6447f3187d6f27ce  
**Data:** 2026-12-29  
**Trilha:** standard  
**Autor:** architect-agent  

---

## 1. Objetivo e escopo

Este é o TRD completo e autocontido da demanda dem_4c45a8fc7d3d: consolida todas as decisões de arquitetura AD-01 a AD-34, o histórico de migrações do esquema até a versão 13, a matriz de rastreabilidade com os critérios de aceite, o inventário de componentes e o estado dos achados. Nenhuma seção depende de documento externo ou de versão anterior.

Esta versão 7 é uma revisão documental: o conteúdo técnico, as decisões AD-01 a AD-34, os achados fechados e a verificação são os mesmos da versão 6; as referências de código deixam de indicar números de linha e passam a indicar arquivo + função/símbolo ou commit.

O documento descreve o estado do código no commit efafc6084822e6b8ad0b1d9b6447f3187d6f27ce (HEAD):

- **AD-01 a AD-24:** decisões já implementadas nas versões anteriores do TRD (SOULs em arquivo, roteamento de skills, hook daemon, multi-board, exportação HTML, gate plan_review, CLI de cards, WIP/dependências, adapters, release, doctor, skills de papel, restart_phase, auto-sessão, aprendizado por ciclo, ciclos históricos, atlas com drawio, endurecimento de segurança, FINDING-M17, métricas de relatório, notificações, dispatcher/flow ops, página de saúde, README e Codex).
- **AD-25:** funil de fluxo (#92) e custo estimado por card/membro (#100) em `report.py`; sem preços padrão; agregados parciais honestos com `—` nomeando a fonte ausente; lista de detalhes ausentes limitada a 10 itens com «… e mais N» (commits 6179311, fe783eb; limite consolidado em efafc60).
- **AD-26:** turno de fechamento de critério QA em card `done` estritamente restrito a fechar critério `open` existente com evidência; QA não pode criar nem reabrir critério em card concluído e não pode mover o card (commits 761621b, efafc60).
- **AD-27:** verificador de claims aprimorado — intervalos de linhas, listas, commits fixados e IDs de evidências; uma claim só é `verified` quando toda referência confere (commit 27981e6).
- **AD-28:** endurecimento de segurança fechando achados L6–L43 e M1–M12 (commit 94776ba).
- **AD-29:** guarda de infraestrutura em `hook.py` — agentes não podem tocar configurações/perfis do Hermes, o launcher ou os dados do kit; escrita restrita ao projeto ou ao scratch da sessão; `nusm_register_project` e `nusm_open_demand` bloqueados para agentes (commit b7b7af2).
- **AD-30:** tabela de modelos por provedor (`STRONG`/`CHEAP`) com override em `config.json`; detecção de quota ampliada (commit b7b7af2).
- **AD-31:** decisões tardias de gate — `Service.late_gates()` oferece ao operador gates que a demanda passou sem aprovação do documento mais recente; board exibe gate tardio (commit 86bde8c).
- **AD-32:** TRD-update step — toda `architect_validation` deve declarar `trd: unchanged` ou `trd: vN`; ciclo não sai de execução enquanto o TRD mais recente não estiver aprovado (commit 86bde8c).
- **AD-33:** board iniciado com `CREATE_BREAKAWAY_FROM_JOB` no Windows; sobrevive ao agente/MCP server que o iniciou (commit 86bde8c).
- **AD-34:** CI/release com privilégio mínimo e todas as actions do GitHub fixadas a SHAs completos (commit b7b7af2).

**Correções consolidadas nesta versão (commit efafc60):**

1. **QA em card `done`:** `Service.add_criterion()` recusa `qa-agent` em card `done` (`wrong_column`); `Service.set_criterion()` em card `done` recusa qualquer critério que não esteja `open` ou qualquer pedido de status `open` — QA apenas fecha critério `open` existente com evidência `test_result` (ou `product_validation` para critério de PRD). `tests/test_qa_done_criterion.py` cobre criação e reabertura recusadas.
2. **Reversão `Store.downgrade`:** passos DOWN explícitos 13..9, alvo mínimo 8; backup SQLite consistente + sidecar `.sha256` antes do DDL destrutivo; `tests/test_hardening.py` restaura o backup de ponta a ponta via `backup.restore()` e compara `iterdump` pré-downgrade e `PRAGMA integrity_check`.
3. **Lista de ausentes limitada a 10 itens:** `_capped_join()` com `MISSING_MAX_ITEMS=10` exibe 10 itens e «… e mais N»; usado no agregado parcial do funil e no custo total incompleto (após deduplicar motivos).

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
- Pidfile `{NUSM_HOME}/hook-daemon.pid` (JSON: pid, port, token) com permissões 0o600; diretório 0o700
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

**Reconciliação:** a implementação real é uma `CREATE TABLE` completa em `_UPGRADES[7]` (`store.py`), não um `ALTER TABLE`.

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
- **Segredo de sessão por stdin**: `_default_runner()` em `auto_session.py` gera o segredo via `secrets.token_urlsafe()` e o passa a `hermes.run_agent` com `auto_session_id` e o segredo de sessão. Em `adapters/hermes.py`, `run_agent()` entrega o segredo ao processo filho por **stdin** (`runner(cmd, input=segredo, text=True, ...)`, pipe privado apenas para esse filho); o segredo nunca entra em `argv` (`cmd`), nunca entra no ambiente compartilhado (`env` carrega apenas `NUSM_AGENT`, `NUSM_DEMAND` e `NUSM_AUTO_SESSION_ID`) e nunca é persistido no banco (`auto_sessions.token` fica vazio).
- Quota global padrão: 3 sessões concorrentes (`DEFAULT_MAX_CONCURRENT`)
- **Migração M-06** (`_UPGRADES[8]` em `store.py`): `CREATE TABLE auto_sessions(id, demand_id, agent, token, status CHECK('reserved','running','done','failed'), triggered_by_gate, created_at, finished_at)`

**Reconciliação:** o segredo é entregue por stdin, como descrito acima; não passa por `argv`, ambiente nem banco.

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

**Interface:** a validação usa `parse_learning()` sobre o campo `data` do evidence (armazenado como JSON comprimido com zlib).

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

**Notas de implementação:** `is_kit_cycle` está em `_UPGRADES[10]` junto com `cycle_snapshots`; o versionamento usa `meta.schema_version`; o sidecar `.sha256` foi adicionado na correção do commit d7a912c.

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

**Card:** `tas_53525b7ea053` (DONE). Implementação toda em `report.py` + `tests/test_report_metrics.py`; **sem alteração de schema**.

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
- Schema **v13** (`_UPGRADES[13]` em `store.py`: `dispatcher_items` + `card_audits`; idêntico em `schema.sql`); `apply.TABLES`/`KIND_TABLES` incluem as tabelas novas.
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

### AD-25 — Funil de fluxo (#92) + custo estimado por card/membro (#100) [implementado — commits 6179311, fe783eb; limite de lista em efafc60]

**Card:** `tas_0135135922b0` (DONE). Implementação toda em `report.py` + `tests/test_report_funnel_cost.py`; **sem alteração de schema**.

**Funil de fluxo (#92):**
- `compute_flow_funnel(store, demand_id)` em `report.py` calcula por card e por demanda os estágios: espera por dependência (via `card_deps` → transições `done`), fila (via `dispatcher_items` `queued`/`claimed`), execução (primeira transição `dev` → primeira transição `done`) e espera humana (via `documents`/`decisions` sem `card_id`, nível de demanda).
- Todos os números 100% do banco; instrumentação ausente → `None` + `missing` nomeando a fonte; agregado parcial da demanda (algum card sem medição) → `None` + `"demanda parcial (agregado não somado)"` nomeando o card e a fonte.
- **Lista de ausentes limitada a 10 itens:** `MISSING_MAX_ITEMS=10` e `_capped_join(items, sep="; ", limit=10)` em `report.py`; quando há mais de 10 itens, a saída mostra os 10 primeiros e acrescenta `"; … e mais N"`. Usado em `compute_flow_funnel()` (detalhe do agregado parcial do funil em `report.py`) e em `compute_estimated_cost()` (motivos do custo total incompleto em `report.py`, após `dict.fromkeys` deduplicar motivos repetidos). O limite é por quantidade de itens; o helper materializa a sequência e não impõe teto de caracteres nem de memória. Teste `test_missing_text_is_capped` em `tests/test_hardening.py`: 25 entradas → 10 itens + «… e mais 15»; `["a", "b"]` → `"a; b"`. O teste exercita o helper diretamente, não os dois renderizadores de ponta a ponta.
- Renderização: seção `## Flow` em `render_markdown()` e seção correspondente em `render_html()` com `—` para dados ausentes e escape de títulos.

**Custo estimado (#100):**
- Tabela de preços local datada em meta, chave `metrics.price_table`: `get_price_table()`/`set_price_table()` com validação — somente `date`, `currency`, `prices`; classes `input`/`output`/`cache_read`/`cache_write`; valor finito positivo (rejeita `bool`/`NaN`/`Inf`/negativo); data ISO estrita YYYY-MM-DD; caps `MAX_PRICE_TABLE_PROVIDERS=32`, `MAX_PRICE_TABLE_CLASSES=32`, `MAX_PRICE_TABLE_MODELS=16` e `MAX_PRICE_VALUE=1_000_000.0` por milhão de tokens; meta corrompida → `None`.
- **Sem preços padrão**: sem tabela configurada → `total_cost=None`, `missing="metrics.price_table"`, rótulo `—` em Markdown e HTML.
- `compute_estimated_cost(store, demand_id)` em `report.py`: por card, por membro, não atribuído (runs sem `card_id`) e total = tokens × preço/1M da tabela datada; rótulo `"estimado"` + `table_date`; guarda overflow (`math.isfinite`); soma total não finita → `None` + `"custo total excede limite numérico (overflow)"`.
- Renderização: seção `## Custo estimado` em Markdown e HTML com tabelas por card e por membro; escape de títulos.

**Arquivos afetados:** `src/nowuseeme/report.py`, `tests/test_report_funnel_cost.py`, `tests/test_hardening.py`

**Rastreabilidade:** parity #92 #100

---

### AD-26 — Turno de fechamento de critério QA em card done, restrito a critério existente [implementado — commits 761621b, efafc60]

**Card:** `tas_ae67248800ed` (DONE). Extensão de `src/nowuseeme/service.py`; **sem alteração de schema**.

**Problema:** Um critério aberto vinculado a um card `done` nunca podia ser fechado porque `check_turn` recusava `qa-agent` em qualquer coluna fora de `qa`; e um turno de QA em card `done` não podia servir para criar ou reabrir critérios.

**Decisão implementada:**
- `Service.check_turn()` em `service.py` (exceção para QA em card `done`): única exceção — agente `qa-agent` + coluna do card `done` + existência de pelo menos um critério com `status='open'` naquele card (consulta parametrizada `SELECT 1 FROM criteria WHERE card_id=? AND status='open' LIMIT 1`). Sem critério aberto, ou com critério apenas `failed`/`verified`, → `Refused(wrong_column)` como antes.
- `Service.add_criterion()` em `service.py`: autores permitidos em `CRITERION_AUTHORS` em `service.py` — `product-agent`, `architect-agent`, `planner-agent`, `qa-agent`, `manager-agent`, `operator`; fora da lista → `Refused(wrong_role)`. Quando `actor == "qa-agent"` e o card está em `done` → `Refused(wrong_column, "QA may only close existing criteria on a done card")`. QA não cria critério em card concluído.
- `Service.set_criterion()` em `service.py`: somente `qa-agent`; para critério ligado a card `done`, recusa se o critério não está `open` ou se o status pedido é `open` → `Refused(wrong_column, "QA may only close existing open criteria on a done card")`. Assim QA só fecha critério `open` existente (`verified` ou `failed`), nunca reabre nem altera critério já fechado. `verified` exige evidência (`test_result`; ou `product_validation` para critério de origem `prd`).
- `Service.move_card()` em `service.py`: `frm=='done'` → `Refused(illegal_move)` antes de qualquer verificação de papel; nenhum ator pode mover um card `done`, inclusive no turno de QA.
- `Service.advance_phase()` em `service.py`: valida `PHASE_ADVANCERS` em `service.py` — `product-agent`, `architect-agent`, `planner-agent`, `manager-agent`, `operator`, `assistant-proxy`; fora da lista → `Refused(wrong_role)`. Estar na lista não substitui os gates.
- O turno é auditado como qualquer outro turno normal; `hermes.run_agent` chama `check_turn` e segue o runner padrão, sem branch especial.
- `developer-agent` e `security-agent` continuam com `wrong_column` em cards `done`, mesmo com critério aberto.
- **MCP:** `nusm_add_criterion` exige `actor` no schema em `mcp_server.py`; a descrição curta lista product, architect, planner, qa e manager e omite `operator`, que o serviço aceita. Observação documental, sem efeito funcional.

**Testes (`tests/test_qa_done_criterion.py`):** `test_qa_cannot_add_or_reopen_criteria_on_done_card` confirma `add_criterion` recusado e reabertura de critério verificado recusada para `qa-agent` em card `done`; `test_qa_refused_on_done_card_without_open_criteria`; `test_qa_allowed_on_done_card_with_open_criterion`; `test_set_criterion_with_test_result_evidence_works_on_done_card`; `test_done_card_cannot_be_moved_in_qa_turn` (6 colunas → `illegal_move`); `test_other_agents_still_refused_on_done_card`; `test_failed_criterion_does_not_allow_qa_on_done_card`.

**Arquivos afetados:** `src/nowuseeme/service.py`, `tests/test_qa_done_criterion.py`

**Rastreabilidade:** CARD-QA-CRITERIA-DONE, CARD-QA-CRITERIA-DONE (fechamento), crt_8c46fc524bbe

---

### AD-27 — Verificador de claims aprimorado [implementado — commit 27981e6]

**Problema:** O verificador anterior só aceitava uma única referência de arquivo por claim; referências compostas com intervalos/listas de linhas e fixação a commit eram marcadas como `contradicted`.

**Decisão implementada:** Refatoração de `src/nowuseeme/claims.py`; **sem alteração de schema**.

- `_FILE_TOKEN` em `claims.py`: parseia referências de arquivo com intervalos de linhas, listas de linhas e fixação a commit (SHA antes ou depois da referência).
- `_SHA_TOKEN`: verifica bare commit SHAs (misto de dígitos e letras); `_looks_like_sha()` descarta números puros e palavras.
- `_ID_TOKEN`: verifica IDs `evd_`, `crt_`, `tas_`, `epi_` contra as tabelas do banco (`_ID_TABLE`).
- Classe `_Repo` em `claims.py`: acesso cacheado ao repositório — `commit_exists()` via `git cat-file -e`, `_names()` via `git ls-tree` ou `git ls-files`.
- Uma claim é **verified** somente quando toda referência confere; **contradicted** quando qualquer referência falha; **unverifiable** quando nada pode ser verificado mecanicamente.

**Arquivos afetados:** `src/nowuseeme/claims.py`, `tests/test_claims.py`

**Rastreabilidade:** fix(claims)

---

### AD-28 — Endurecimento de segurança: fechamento dos achados L6–L43 e M1–M12 [implementado — commit 94776ba]

**Sem alteração de schema.** Correções em batch sobre múltiplos módulos.

**Resumo dos 30 achados corrigidos:**

| Achado | Correção aplicada |
|---|---|
| L13/L14 | `_latest_learning` em `report.py` trata blobs corrompidos e newlines em itens de aprendizado |
| L15/M7 | links `javascript:` e `data:` não são renderizados como âncoras; valores do atlas são de linha única e limitados |
| L17/L29 | entradas do atlas limitadas por `ATLAS_MAX_ENTRIES`; diagramas drawio limitados |
| L19–L25 | blobs corrompidos e texto markdown não quebram relatórios |
| L22 | banco já na versão atual auto-corrige tabelas/colunas ausentes (`Store.migrate()`) |
| L26 | `save_threat_model()` usa retry on conflict para versionamento |
| L27 | bloqueio `security → qa` considera achados no epic pai e na demanda inteira, não só no `card_id` fornecido |
| L28 | triagem `false_positive`/`redacted` exige nota; em `critical`/`high` o `security-agent` deve citar evidência |
| L32/L33 | remoção do sandbox retenta e reporta restos; projetos podem ser deletados com linha de auditoria |
| L34/L35 | células do `AGENTS.md` não podem fechar o bloco marcado; roots de export são canônicos, sem symlinks |
| L36–L38 | recibo de notificação, mensagem do thread e arquivo outbox comitam como uma unidade; apenas menções reais `@operator`; cap por execução |
| L39 | deleção de demanda remove também `dispatcher_items` e `card_audits` (`DEMAND_TABLES`) |
| L40/L41 | erros do dispatcher são mascarados; `complete()`/`fail()` verificam sempre o dono do claim |
| L42/L43 | doctor recusa nomes de branch que se parecem com opções; executa `gh` no root do projeto; lê o banco em modo somente-leitura |
| M1/M2 | render de SOUL e caminhos de skill permanecem dentro do pacote |
| M4 | doctor nunca envia sinal a um PID (`EPERM` conta como vivo; `os.kill(pid, 0)` enviaria CTRL_C no Windows) |
| M10 | configuração WIP inválida não trava nem interrompe o serviço |
| M12 | corpos de hook oversized limitados a `MAX_HOOK_BODY` |

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/dispatcher.py`, `src/nowuseeme/doctor.py`, `src/nowuseeme/docs_export.py`, `src/nowuseeme/notify.py`, `src/nowuseeme/profiles/__init__.py`, `src/nowuseeme/report.py`, `src/nowuseeme/sandbox.py`, `src/nowuseeme/skills_router.py`, `src/nowuseeme/store.py`, `src/nowuseeme/hook_daemon.py`, `src/nowuseeme/app.py`, `src/nowuseeme/apply.py`, `src/nowuseeme/auto_session.py`, `tests/test_flow_ops.py`, `tests/test_security.py`

**Rastreabilidade:** fix(security)

---

### AD-29 — Guarda de infraestrutura em `hook.py` [implementado — commit b7b7af2]

**Problema:** Agentes que encontravam fricção corrigiam a infraestrutura por conta própria — projetos de teste no banco real, servidor MCP em diretório temporário apontado ao próprio perfil, reescrita do launcher. Instruções não foram suficientes.

**Decisão implementada:** `_infra_guard()` em `src/nowuseeme/hook.py`; **sem alteração de schema**.

**Regras do guarda:**

- **MCP bloqueados para agentes** (`_HOST_ONLY_MCP`): `nusm_register_project` e `nusm_open_demand` — devolvem `Refused` com mensagem clara apontando o sandbox para testes.
- **Escrita fora do projeto** (`_write_violation()`): ferramentas de escrita (`write_file`, `patch`, `edit_file`, `delete_file`) têm o caminho verificado; qualquer caminho fora do CWD do projeto ou fora do scratch da sessão Hermes é bloqueado. O data dir do kit também bloqueia independentemente do CWD.
- **Escrita no scratch da sessão permitida** (`_scratch_ok()`): paths dentro de `…/hermes/[profiles/<p>/]cache/scratch` são permitidos para probes e arquivos temporários.
- **Comandos de shell** (`_shell_violation()`): texto dos argumentos verificado contra padrões de Hermes config/profiles, o launcher (`nusm_launch.py`, `nusm`, `nusm.exe`) e o data dir do kit.
- **CLI do kit para agentes** (`AGENT_CLI`): agentes podem executar apenas os subcomandos de leitura/sandbox do kit (`status`, `report`, `doctor`, `export`, `export-history`, `secret-scan`, `sandbox`, `health`, `export-agents-md`, `notify-list`, `--version`, `--help`, `-h`); qualquer outro subcomando é recusado.
- **Personificação bloqueada**: se o argumento `--actor` difere do agente corrente, o shell é bloqueado.
- **Arquivos Hermes** (`_HERMES_FILES`): padrões `config.yaml/.env/auth.json/SOUL.md/mcp_servers/shell-hooks-allowlist.json` dentro de qualquer diretório `hermes/` são sempre bloqueados.

**Arquivos afetados:** `src/nowuseeme/hook.py`, `tests/test_hook_guard.py`

**Rastreabilidade:** fix(guard)

---

### AD-30 — Tabela de modelos por provedor consultoria + override via `config.json` + detecção de quota [implementado — commit b7b7af2]

**Problema:** Sem modelo configurado para `openai-codex` e `nous`, o runtime caía para o modelo padrão do perfil (Anthropic), fazendo toda a cadeia de fallback falhar com mensagem de quota da Anthropic.

**Decisão implementada:** Extensão de `src/nowuseeme/adapters/hermes.py`; **sem alteração de schema**.

- `STRONG` e `CHEAP` em `adapters/hermes.py`: dicionários com modelo por provedor:
  - `anthropic`: `claude-sonnet-4-6` (strong) / `claude-haiku-4-5` (cheap)
  - `openai-codex`: `gpt-6.2-astra` (strong e cheap)
  - `nous`: `deepseek/deepseek-v4.1-flash-1214` (strong e cheap)
- `model_for(agent, provider)` em `adapters/hermes.py`: seleciona `STRONG` ou `CHEAP` pela tier do agente, aplica override de `{data_dir}/config.json` via `load_config().get("models")` → `{"strong": {...}, "cheap": {...}}`; configuração inválida nunca para o agente (captura toda exceção e usa a tabela embutida).
- `_QUOTA` em `adapters/hermes.py`: regex ampliada para cobrir `usage_limit`, `rate-limit`, `retry after` além dos padrões anteriores.
- `install()` nunca cria diretórios (FINDING-L7); `uninstall()` restaura o backup de `AGENTS.md` do usuário (FINDING-L6).

**Arquivos afetados:** `src/nowuseeme/adapters/hermes.py`, `src/nowuseeme/adapters/claude_code.py`, `src/nowuseeme/adapters/codex.py`, `tests/test_hermes_adapter.py`

**Rastreabilidade:** fix(providers)

---

### AD-31 — Decisões tardias de gate (`Service.late_gates`) [implementado — commit 86bde8c]

**Problema:** Um gate adicionado ao fluxo depois que a demanda já passou aquela fase (p. ex., `plan_review` ativado enquanto dem_4c45a8fc7d3d estava em execução) ficava sem decisão registrada, e a demanda só poderia encerrar sem aprovação do operador para aquele gate.

**Decisão implementada:** Extensão de `src/nowuseeme/service.py` e `src/nowuseeme/board.py`; **sem alteração de schema**.

- `Service.late_gates(demand_id)` em `service.py`: retorna a lista de gates cujas fases a demanda aberta já passou sem que haja aprovação do documento mais recente do gate. Para cada fase passada, verifica `flow.gate_for(phase)`, existência de documento (via `latest_document()`) e ausência de decisão aprovada (via `_gate_open()`).
- `Service.decide()` em `service.py`: aceita `gate` não só quando é o gate da fase atual, mas também quando está em `late_gates(demand_id)`; o gate tardio nunca move a demanda nem reabre gates já decididos.
- `board.py`: ao renderizar o gate para uma demanda, verifica se existe gate tardio (`late_gates()`); exibe-o marcado como `late=True` para decisão do operador.

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/board.py`, `tests/test_service.py`, `tests/test_hardening.py`

**Rastreabilidade:** feat(flow)

---

### AD-32 — TRD-update step: toda `architect_validation` declara `trd: unchanged` ou `trd: vN` [implementado — commit 86bde8c]

**Problema:** O ciclo podia sair de execução com o TRD desatualizado em relação ao código entregue, sem que o operador soubesse que havia mudanças de schema, interface ou decisão não documentadas.

**Decisão implementada:** Extensão de `src/nowuseeme/service.py`; **sem alteração de schema**.

- `Service._check_trd_line(demand_id, data)` em `service.py`: chamado por `add_evidence()` quando `kind="architect_validation"`. O texto da evidência é varrido por `_TRD_LINE = re.compile(r"(?im)^\s*trd\s*:\s*(unchanged|v(\d+))\b")`.
  - Se a linha `trd:` estiver ausente → `Refused(trd_line_missing)` com mensagem clara.
  - Se `trd: vN` → verifica se o TRD mais recente da demanda tem version == N; versão errada → `Refused(trd_stale)`.
- `Service.advance_phase()` em `service.py`: ao sair de execução (trilha não-lean com TRD existente), verifica `_gate_open(demand_id, "trd")`; TRD não aprovado → `Refused(trd_stale)`.
- `src/nowuseeme/profiles/souls/architect-agent.md` e `src/nowuseeme/skills/architect/SKILL.md` atualizados com instrução explícita sobre o step.

**Arquivos afetados:** `src/nowuseeme/service.py`, `src/nowuseeme/profiles/souls/architect-agent.md`, `src/nowuseeme/skills/architect/SKILL.md`, `tests/test_service.py`, `tests/test_hardening.py`

**Rastreabilidade:** feat(flow)

---

### AD-33 — Board iniciado com `CREATE_BREAKAWAY_FROM_JOB` [implementado — commit 86bde8c]

**Problema:** No Windows, agentes, servidores MCP e terminais frequentemente rodam dentro de um job object que termina todos os processos ao ser fechado; `DETACHED_PROCESS` sozinho não sai do job, e o board morria junto com o agente ou servidor MCP que o havia iniciado.

**Decisão implementada:** Extensão de `src/nowuseeme/board.py`; **sem alteração de schema**.

- `CREATE_BREAKAWAY_FROM_JOB = 0x01000000` definida em `board.py`.
- `_spawn_detached(cmd, env, kw, popen)` em `board.py`: no Windows, adiciona `CREATE_BREAKAWAY_FROM_JOB` às `creationflags`; captura `PermissionError` (job proíbe breakaway) e recai para start normal — o board ainda inicia, mas vive apenas enquanto o job existir.
- Fora do Windows: comportamento inalterado.

**Arquivos afetados:** `src/nowuseeme/board.py`

**Rastreabilidade:** feat(flow)

---

### AD-34 — CI/release com privilégio mínimo e ações fixadas a SHAs completos [implementado — commit b7b7af2]

**Problema:** Actions referenciadas por tag (`actions/checkout@v4`) podem ser atualizadas por terceiros para apontar a código malicioso; permissões de escrita globais nos workflows aumentavam a superfície de ataque.

**Decisão implementada:** Atualização de `.github/workflows/ci.yml` e `.github/workflows/release.yml`; **sem alteração de schema**.

**`ci.yml`:**
- `permissions: {contents: read}` no nível do workflow (todos os jobs herdam).
- Todas as actions fixadas a SHAs completos: `actions/checkout@11d5960a326750d5838078e36cf38b85af677262` (v4), `actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065` (v5).

**`release.yml`:**
- `permissions: {}` no nível do workflow (nenhuma permissão padrão).
- Cada job solicita apenas o que precisa: `sanitise` → `{contents: read}`; `semver` → `{contents: read}`; `build` → `{contents: read}`; `publish` → permissão OIDC de id-token e escrita de contents (apenas este job cria release e publica no PyPI).
- Forbidden-terms check corrigido: `env.FORBIDDEN_TERMS` movido para nível do job (estava no nível do step, onde `if:` não enxerga variáveis de ambiente daquele mesmo step).
- Actions fixadas ao mesmo SHA completo do `ci.yml`.

**`scripts/skills_lint.py`:**
- Valida que todo pin de terceiros é um SHA completo (40 hex); licença `CC-BY-4.0` verificada (FINDING-L3/L4/M2).

**Arquivos afetados:** `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `scripts/skills_lint.py`

**Rastreabilidade:** fix(supply-chain), FINDING-M5, FINDING-M6

---

## 3. Esquema do Banco de Dados — Histórico de Migrações e Reversão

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
| v12 | 12 | notifications(id, demand_id, item_kind, item_ref, channel, sent_at, acknowledged_at, batch_id) + índice único ix_notifications_item(item_kind, item_ref) | AD-21 / CARD-NOTIFY |
| v13 | 13 | dispatcher_items(id, demand_id, card_id, parent_id, status, attempts, ...) + card_audits(id, demand_id, card_id, action, actor, reason, detail, created_at) | AD-22 / CARD-FLOW-OPS |

**O schema permanece em v13 no commit de referência efafc60.**

**Reversão de esquema (FINDING-L16, fechado):**

- `Store.downgrade(to_version, backup_dir) -> Path` em `store.py` reverte o esquema para um kit anterior. Aceita `MIN_DOWNGRADE <= to_version < current`, com `MIN_DOWNGRADE = 8` em `store.py`; alvo fora da faixa (p. ex. 3) → `ValueError`.
- `_DOWNGRADES` em `store.py` define passos DOWN explícitos, do mais novo para o mais antigo: 13 remove `card_audits` e `dispatcher_items`; 12 remove `notifications`; 11 remove `security_findings` e `threat_models`; 10 remove `cycle_snapshots` e a coluna `is_kit_cycle` de `demands`; 9 remove `atlas_tech` e `atlas_rules`.
- Antes de qualquer DDL destrutivo, `downgrade()` grava um backup SQLite consistente (API `sqlite3.Connection.backup`) em `backup_dir/nowuseeme-v<current>-pre-downgrade-<ts>.db` e o sidecar `.sha256` com `_sha_file()`. Em seguida, na transação de `self.write()`, executa os passos DOWN e atualiza `meta.schema_version` para `to_version`, devolvendo o caminho do backup.
- A reversão elimina os dados das estruturas removidas; a restauração é feita por `backup.restore(backup, destino, backup_dir)`, que verifica o sidecar `.sha256`. Reabrir com o kit atual recria o esquema na versão 13, mas não restaura os dados descartados.
- **Verificação de ponta a ponta (`test_downgrade_backs_up_then_drops_newer_tables` em `tests/test_hardening.py`):** num banco v13 com uma notificação inserida, captura `before = list(st.conn.iterdump())`; chama `downgrade(8, ...)`; confere que o backup existe e que o sidecar `.sha256` iguala `_sha_file(backup)`; confere `schema_version()==8` e que `atlas_rules`, `cycle_snapshots`, `threat_models`, `notifications`, `dispatcher_items` e a coluna `is_kit_cycle` foram removidos; rejeita o alvo 3 com `ValueError`; reabre com `Store` e confirma o reupgrade para v13; restaura o backup em `recovered.db` via `restore(backup, recovered_path, self.home / "bk")`; compara `list(recovered.iterdump()) == before` e `PRAGMA integrity_check == "ok"`.
- **Cobertura:** o teste cobre o caminho 13→8 (portanto todos os passos DOWN 13..9) e a restauração integral. Combinações intermediárias (ex.: 13→10) e versões abaixo de 8 não são exercitadas individualmente.
- Reverter o esquema não é uma migração nova nem um comando CLI de downgrade; apenas mudar o número da versão deixaria a estrutura incompatível.

---

## 4. Rastreabilidade com Critérios de Aceite

| AC | AD | Card | Status |
|---|---|---|---|
| AC-01 | AD-01 | tas_e41cfb9283ef | DONE |
| AC-02 | AD-02, AD-12 | tas_0dcb86a308a6 | DONE |
| AC-03 | AD-13 | tas_d4b059ac5757 | DONE |
| AC-04 | — | tas_2aea4131a232, tas_7ea1dce44415 | DONE (crt_8c46fc524bbe VERIFICADO) |
| AC-05 | AD-09 | tas_a0a3b5671443 | DONE |
| AC-06 | AD-08, AD-16, AD-17, AD-18 | vários | DONE |
| AC-07 | AD-11 | tas_c0dd51f3f938 | DONE |
| AC-08 | AD-09 | tas_a0a3b5671443 | DONE |
| AC-09 | AD-14 | tas_d2690d1c0263 | DONE |
| AC-10 | AD-17 | tas_3d4bdc71f554 (md+html), tas_a282d4f2dc2a (.drawio) | DONE |
| AC-11 | AD-10, AD-34 | tas_e739c34ab793 | DONE |
| AC-12 | AD-18, AD-19, AD-28 | tas_1ff6d961a0a5, tas_78999230b94e | DONE |
| AC-13 | AD-05 | tas_cc357d87f8fd | DONE |
| AC-14 | AD-06 | tas_2a6361ad2093 | DONE |
| AC-15 | AD-07 | tas_76b8b50dd174 | DONE |
| AC-16 | AD-08 | tas_027283d7c2de | DONE |
| AC-17 | AD-03 | tas_78c4389d272c | DONE |
| AC-18 | AD-04 | tas_c4cd5ae4ddf4 | DONE |
| AC-19 | AD-15 | tas_62b56494e1b4 | DONE |
| AC-20 | AD-16 | tas_0fe4f8e7ad34 | DONE |

**Cards adicionais implementados:** AD-20/#91..#112 → CARD-METRICS-A (1368d66, 6f71103); AD-21/#51 #81 → CARD-NOTIFY (fb69651); AD-22/#77 #79 #82 → CARD-FLOW-OPS (0fa3767); AD-23/#103 #65 → CARD-HEALTH-DOCS (4970f20); AD-24/#189 #160 → CARD-README-CODEX (277e3f9); AD-25/#92 #100 → CARD-METRICS-B (6179311, fe783eb; limite de lista em efafc60); AD-26 → CARD-QA-CRITERIA-DONE (761621b, efafc60); AD-27 → fix(claims) (27981e6); AD-28 → fix(security) (94776ba); AD-29/AD-30/AD-34 → fix(guard/providers/supply-chain) (b7b7af2); AD-31/AD-32/AD-33 → feat(flow) (86bde8c).

---

## 5. Componentes implementados no commit de referência (efafc60)

```
src/nowuseeme/
  auto_session.py          AD-14: reserva/dispatch/release atômicos; segredo por stdin
  backup.py                AD-16: restore com verificação de sidecar .sha256
  board.py                 AD-04: multi-sessão, /api/sessions, isolamento
                           AD-33: CREATE_BREAKAWAY_FROM_JOB (Windows)
  claims.py                AD-27: verificador multi-ref (ranges, listas, SHAs, IDs)
  cli.py                   AD-07, AD-11, AD-13, AD-16, AD-21, AD-22, AD-23: CLI completo
  context.py               AD-02, AD-17, AD-18: skills, atlas, threat_model
  dispatcher.py            AD-22: dispatcher TTL/retry/cooldown/promoção por pai
  doctor.py                AD-11, AD-22: --fix, --json, exit codes, checagem de MR mergeado
  docs_export.py           AD-05, AD-17, AD-23: HTML, atlas md+html+drawio, health.html, AGENTS.md
  hook.py                  AD-29: _infra_guard — bloqueia toque à infra, escrita fora do projeto
  hook_client.py           AD-03: auto-start daemon
  hook_daemon.py           AD-03: HTTP 18766, WAL, idle timeout
  mcp_server.py            todos os ADs: ferramentas MCP (inclui unlock/retry/verify)
  notify.py                AD-21: watchdog de fila humana + recibo durável
  redact.py                AD-18: find_secret_spans, mascaramento
  report.py                AD-15, AD-20, AD-23, AD-25: learning, métricas, health, funil, custo
                           AD-25: _capped_join MISSING_MAX_ITEMS=10 em report.py
  security.py              AD-18, AD-19: severity_blocks, scanner, triagem
  service.py               AD-04..AD-32: lógica de negócio central
                           AD-26: check_turn — QA em card done só com critério open
                           AD-26: add_criterion e set_criterion — QA não cria nem reabre
                           AD-26: CRITERION_AUTHORS, PHASE_ADVANCERS em service.py
                           AD-31: late_gates() — gates tardios
                           AD-32: _check_trd_line() — TRD-update step
  skills_router.py         AD-02: route(role, card_type)
  store.py                 v1-v13: migrações, store.write() (BEGIN IMMEDIATE)
                           AD-L16: _DOWNGRADES e downgrade em store.py
  profiles/souls/*.md      AD-01: 9 SOULs como arquivos
  skills/*/SKILL.md        AD-12, AD-32: skills por papel; architect inclui TRD-update step
  adapters/hermes.py       AD-09, AD-30: adapter Hermes; segredo por stdin; modelos por provedor
  adapters/claude_code.py  AD-09, AD-30: adapter Claude Code
  adapters/codex.py        AD-09, AD-24: capacidades em CAPABILITIES
.github/workflows/
  ci.yml                   AD-10, AD-34: actions SHA-fixadas; contents:read
  release.yml              AD-10, AD-34: permissões mínimas por job; actions SHA-fixadas
scripts/
  skills_lint.py           AD-34: valida pins SHA completos e licenças
```

---

## 6. Achados

**Nenhum achado aberto nesta versão.**

**Achados fechados nesta revisão (commit efafc60):**

| ID | Situação | Fechamento e evidência |
|---|---|---|
| FINDING-L16 | FECHADO | `Store.downgrade(to_version, backup_dir)` com passos DOWN explícitos 13..9, alvo mínimo 8, backup SQLite consistente + sidecar `.sha256` antes do DDL e atualização transacional de `meta.schema_version` (`Store.downgrade` e `_DOWNGRADES` em `src/nowuseeme/store.py`). Restauração verificada de ponta a ponta em `test_downgrade_backs_up_then_drops_newer_tables` (`tests/test_hardening.py`): `downgrade(8)`, hash do backup igual a `_sha_file`, estruturas removidas, alvo 3 rejeitado, reupgrade a v13, `backup.restore()` e comparação `iterdump` pré-downgrade + `PRAGMA integrity_check == "ok"`. Cobertura: caminho 13→8; combinações intermediárias e versões <8 não exercitadas. |
| FINDING-METRICS-B-LOW | FECHADO | Lista de detalhes ausentes limitada a 10 itens: `MISSING_MAX_ITEMS=10` e `_capped_join()` em `src/nowuseeme/report.py` produzem 10 itens + `"; … e mais N"`; usado no missing do agregado parcial do funil em `compute_flow_funnel()` (`report.py`) e no custo total incompleto em `compute_estimated_cost()` após deduplicar motivos. O agregado parcial continua `None` nomeando card e fonte; o limite é de itens, não de caracteres/memória. Teste `test_missing_text_is_capped` em `tests/test_hardening.py`: 25 entradas → 10 itens + «… e mais 15»; lista curta sem corte. O teste exercita o helper diretamente, não os renderizadores de ponta a ponta. |
| FINDING-QA-DONE-PRE | FECHADO | Papéis validados (`CRITERION_AUTHORS` e `PHASE_ADVANCERS` em `src/nowuseeme/service.py`; `nusm_add_criterion` exige `actor` no schema em `src/nowuseeme/mcp_server.py`, cuja descrição omite `operator`, aceito pelo serviço). QA em card `done` não cria critério (`add_criterion` em `service.py`), não reabre nem altera critério fechado (`set_criterion` em `service.py`), só fecha critério `open` existente com evidência; `check_turn` em `service.py` abre a janela apenas quando existe critério `open`; o card `done` não pode ser movido (`illegal_move`). Testes em `tests/test_qa_done_criterion.py`. |

**Achados fechados no endurecimento de segurança (commit 94776ba):** L13, L14, L15, L17, L19–L25, L22, L26, L27, L28, L32, L33, L34, L35, L36, L37, L38, L39, L40, L41, L42, L43, M1, M2, M4, M7, M10, M12. FINDING-M5 e FINDING-M6 fechados por commit b7b7af2 (AD-34). FINDING-L3, L4, L6, L7 fechados por b7b7af2. FINDING-M17 fechado por AD-19; FINDING-M16 fechado por AD-18.

---

## 7. Verificação desta versão

- **Commit de referência:** efafc6084822e6b8ad0b1d9b6447f3187d6f27ce (HEAD da branch nusm/dem_4c45a8fc7d3d).
- **Ambiente:** descartável e offline (`NUSM_HOME`, `HOME`, `USERPROFILE`, `LOCALAPPDATA`, `TMP`/`TEMP` apontando para diretório temporário sob o scratch da sessão; proxies removidos; loopback 127.0.0.1 apenas para testes existentes de board/HookDaemon). Nenhum banco operacional foi acessado ou alterado.
- **Testes executados:** `uv run python -m pytest tests/test_qa_done_criterion.py tests/test_hardening.py tests/test_report_funnel_cost.py -q` → **32 passed, 12 subtests passed em 1,10s**. A suíte completa não foi executada nesta revisão.
- **Revisão documental v7:** nenhum código alterado; verificação automática confirmou 0 referências do tipo `arquivo.py:linha` ou `arquivo.py:inicio-fim` no texto humano. O commit de referência permanece `efafc6084822e6b8ad0b1d9b6447f3187d6f27ce`.
- **Limites do escopo:** esta revisão não toma decisão de gate, não avança fase, não move cards, não publica e não altera infraestrutura. A aprovação do gate TRD permanece exclusiva do operador.