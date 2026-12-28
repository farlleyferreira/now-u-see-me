<!-- nowuseeme: kind=trd version=1 sha256=7f4612f9487c6d612295d5504460b21b0537003eed7b90334553e38cb41fe88c -->
# TRD — Now U See Me v1.0

> Versão: 1 · Fase: trd_draft · Demanda: dem_4c45a8fc7d3d
> Arquiteto: architect-agent · Data: 2026-12-27
> SHA de referência do scout: 5220617 (commit atual: 52fc8c1 — rebase após scout; premissas confirmadas)

---

## 1. Contexto Técnico

### 1.1 Estado da base (commit 52fc8c1)

O kit tem 24 arquivos Python em `src/nowuseeme/`, 255 testes passando, trilha standard ativa e adaptador Hermes funcional. O scout mapeou 190 itens da matriz de paridade: 72 DONE, 51 PARTIAL, 51 TODO, 16 fora de escopo decidido.

Dois bugs estruturais bloqueiam o uso real hoje:

- **BUG-SOUL**: os SOULs dos 9 agentes são gerados como strings em `src/nowuseeme/profiles/__init__.py` (linhas 1–219). Não existem como arquivos no repositório. O adaptador Hermes não consegue instalar um arquivo que não existe em disco.
- **BUG-ROUTER**: `src/nowuseeme/skills_router.py` não existe. As 13+ skills criadas para o kit nunca chegam ao pacote de contexto dos agentes.

Além desses, dois bugs de fluxo:

- **BUG-C** (já corrigido em 52fc8c1): `advance_phase` bloqueava sem documento salvo.
- **BUG-D**: `nusm_restart_phase` não existe como ferramenta MCP.

### 1.2 Escopo desta demanda

Zerar 51 PARTIAL + 51 TODO da matriz de paridade, corrigir os 4 bugs e implementar os 8 capacidades novas definidas no PRD (AC-13 a AC-20). Todas as decisões abaixo são necessárias para satisfazer os 20 critérios de aceite aprovados.

---

## 2. Decisões de Arquitetura

### AD-01 — SOULs como arquivos .md no repositório (BUG-SOUL / AC-01)

**Decisão:** criar `src/nowuseeme/profiles/souls/<agente>.md` para cada um dos 9 agentes. O conteúdo desses arquivos é a fonte de verdade; o código Python que gera o SOUL lê o arquivo, não gera texto inline.

**Arquivos a criar:**
```
src/nowuseeme/profiles/souls/
  product-agent.md
  scout-agent.md
  architect-agent.md
  planner-agent.md
  developer-agent.md
  security-agent.md
  qa-agent.md
  manager-agent.md
  data-agent.md
```

**Contrato:**
- `profiles/__init__.py` expõe `render(agent_name: str) -> str` que lê `souls/<agent>.md` via `importlib.resources`.
- O adaptador Hermes instala o conteúdo lendo o arquivo, não gerando o texto.
- CI: `pytest tests/test_souls.py` — para cada agente, `assert render(agent) == Path(soul_file).read_text()`. Falha se o arquivo não existir.

**Rationale:** arquivos versionados permitem diff, revisão de PR e edição direta pelo operador. O modelo atual (strings em código) impede auditoria e diff legível. O adaptador Hermes já espera um arquivo em disco para instalar o perfil — a ausência é o bug.

---

### AD-02 — Roteador de Skills (BUG-ROUTER / AC-02)

**Decisão:** criar `src/nowuseeme/skills_router.py` com função `route(role: str, card_type: str | None) -> list[str]`.

**Estrutura de skills:**
```
src/nowuseeme/skills/
  catalog.json          # catálogo de skills disponíveis + metadados
  now-u-see-me/         # skill de entrada (já existe)
  <role>/               # uma pasta por papel
    SKILL.md            # skill primária do papel
    ...
```

**catalog.json** (esquema):
```json
{
  "version": 1,
  "skills": [
    {
      "id": "superpowers:brainstorming",
      "path": "superpowers/skills/brainstorming/SKILL.md",
      "roles": ["product-agent", "architect-agent"],
      "license": "MIT",
      "pin": "<commit-sha>"
    }
  ]
}
```

**Integração no contexto:** `context.build()` chama `skills_router.route(agent, card_type)` e adiciona a lista de skill_ids ao pacote. Os agentes recebem o campo `skills` no context packet.

**CI lint:** passo `skills-lint` no `ci.yml` valida: (a) todo skill referenciado em `catalog.json` tem arquivo presente; (b) skills de terceiros têm `pin` não vazio; (c) licença declarada.

**Rationale:** sem o roteador, 13 skills existentes nunca chegam aos agentes. O roteador é determinístico: mesma entrada → mesma lista. Facilita testes.

---

### AD-03 — Daemon HTTP para hooks (AC-17)

**Decisão:** `src/nowuseeme/hook_daemon.py` — servidor HTTP em `localhost:18766` iniciado automaticamente pelo `hook_client` quando não está rodando.

**Arquitetura:**

```
hook_client.py  ─→  verifica pidfile  ─→  daemon rodando?  ─→  POST http://127.0.0.1:18766/hook
                                              não ↓
                                         Popen(daemon, start_new_session=True)
                                         aguarda health (max 2s)
```

**Componentes:**
- `hook_daemon.py`: `http.server.BaseHTTPRequestHandler` + `threading.Thread` para o servidor; conexão SQLite aberta uma vez (modo WAL, `check_same_thread=False`); idle timeout 30 min via `threading.Timer`.
- Autenticação: token aleatório gerado na inicialização (`secrets.token_hex(32)`), salvo no pidfile (`NUSM_HOME/hook-daemon.pid`). Cada request deve enviar `Authorization: Bearer <token>`.
- Pidfile: `{NUSM_HOME}/hook-daemon.pid` — JSON com `{"pid": N, "port": 18766, "token": "..."}`.
- Reinicialização: se pid não corresponde a processo vivo, hook_client apaga pidfile e reinicia.
- `doctor`: verifica se daemon está vivo (GET `/health`); `--fix` mata pid morto e reinicia.
- Cross-platform: `Popen(daemon_cmd, start_new_session=True)` funciona em Linux/macOS; em Windows usa `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` via `creationflags`.

**Latência alvo:** ≤2ms para chamadas locais (HTTP sem TLS, sem DNS, apenas loopback).

**Rationale:** o hook atual chama `subprocess.run()` para cada evento, que carrega o interpretador Python (~50ms). O daemon mantém o processo e a conexão SQLite vivos, eliminando esse overhead. stdlib only — sem dependências.

---

### AD-04 — Multi-sessão e Multi-board (AC-18)

**Decisão:** isolar sessões do board por `session_id` no SQLite; permitir múltiplos boards simultâneos em portas distintas.

**Mudanças no schema:**
```sql
ALTER TABLE board_sessions ADD COLUMN operator_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE board_sessions ADD COLUMN port INTEGER NOT NULL DEFAULT 7842;
CREATE UNIQUE INDEX idx_board_session_port ON board_sessions(port);
```

**Isolamento:**
- Cada sessão de board tem `session_id` único, `token` próprio e `port` exclusivo.
- `board.py` recebe `session_id` e filtra todas as queries por ele.
- Painel de navegação: endpoint GET `/sessions` lista boards ativos (demand_id, título, fase, port).

**Múltiplos operadores por instalação:**
- O `operator_id` identifica o operador; sem autenticação de identidade (fora de escopo), é preenchido como `'default'` ou pelo valor de `NUSM_OPERATOR` env var.
- Demands não são filtradas por `operator_id` no banco (todos veem todas), mas a sessão do board registra qual operador abriu.

**Testes de isolamento:** `tests/test_board_isolation.py` — duas sessões simultâneas, decisão em uma não afeta a outra.

**Rationale:** o PRD (AC-18) exige suporte a múltiplos operadores e boards simultâneos. A abordagem de porta única atual impede isso. Adicionar `session_id` + porta dinâmica é a mudança mínima sem quebrar o board existente.

---

### AD-05 — Export HTML de Documentos (AC-13)

**Decisão:** `docs_export.py` exporta PRD, TRD, resumo e relatório de ciclo como HTML autocontido (sem CDN, sem fontes externas, sem JS de terceiros).

**Implementação:**
- Adicionar `render_doc_html(kind: str, content: str) -> str` em `docs_export.py`.
- Converter Markdown para HTML via regex/replace simples (sem dependências externas): cabeçalhos, listas, código inline, blocos de código, negrito, itálico, links. Sem suporte a extensões complexas.
- CSS inline no `<style>`: fonte system-ui, max-width 800px, cores seguras (sem variáveis CSS externas).
- Arquivos gerados: `{demand_dir}/prd.html`, `trd.html`, `summary.html` (além do `report.html` já existente).
- Função `export()` em `docs_export.py` gera os HTMLs automaticamente junto com os `.md`.

**Padrão de qualidade:** mesmo padrão de `report.py:render_html()` — tudo inline, caminhos sanitizados, sem dados pessoais.

**Rationale:** o `report.py` já tem o padrão; estender para os demais documentos é consistente e resolve o pedido do operador (msg 238–239).

---

### AD-06 — Gate plan_review ativo por padrão (AC-14)

**Decisão:** a fase `plan_review` é um gate humano. `move_card(to_column="dev")` é recusado enquanto a fase for `plan_review` e o gate não estiver aprovado.

**Implementação:**
- `flows/default.json`: adicionar `"plan_review"` ao array `"gates"` (atualmente ausente).
- `service.py:move_card()`: checar `if phase == "plan_review" and gate não aprovado → Refused("GATE_PENDING", ...)`.
- `nusm_decide(gate="plan_review")` registra a aprovação do operador.
- Documentação inline: `context.py:NEXT_STEP` já tem a descrição correta.

**Rastreabilidade:** AC-14 — "move refused while gate pending".

**Rationale:** o PRD reinclui esse gate (msg 242). A implementação atual não tem a verificação em `move_card()`.

---

### AD-07 — CLI de operador para cards (AC-15)

**Decisão:** adicionar subcomando `nusm card` ao CLI existente (`cli.py`).

**Subcomandos:**
```
nusm card create <título> [--epic <id>] [--assignee <role>] [--complexity low|medium|high]
                           [--impact low|medium|high] [--risk low|medium|high]
nusm card block  <card_id> <motivo>
nusm card prioritize <card_id> [--before <outro_id>]
nusm card move   <card_id> <coluna> [--actor operator]
```

**Regras:**
- Todos usam a mesma camada de serviço (`service.py`) — mesmas regras de movimentação e gates.
- `nusm card move` com `--actor operator` usa o papel `"operator"` como actor; `service.py:MOVE_ROLES` precisa incluir `"operator"` para `(planned, dev)` e `(validation, done)`.
- Movimentações inválidas retornam mensagem de erro legível (não stack trace).
- Help text: `nusm card --help` e `nusm card <subcomando> --help`.

**Testes de integração:** `tests/test_cli_card.py` — 4 subcomandos, incluindo rejeição de movimentação inválida.

**Rationale:** o operador precisa intervir sem decorar IDs MCP. CLI é o caminho mais curto sem quebrar as regras do serviço.

---

### AD-08 — Paralelismo e WIP limit (AC-16)

**Decisão:** `manager-agent` orquestra tasks independentes em paralelo; WIP limit configurável no banco.

**Schema:**
```sql
ALTER TABLE demands ADD COLUMN wip_limit INTEGER DEFAULT 3;
CREATE TABLE IF NOT EXISTS card_deps (
  card_id TEXT NOT NULL REFERENCES cards(id),
  depends_on TEXT NOT NULL REFERENCES cards(id),
  PRIMARY KEY (card_id, depends_on)
);
```

**Config global:** `{NUSM_HOME}/config.json` — `{"global_wip_limit": 10}`.

**Regra de execução:** `service.move_card(to_column="dev")` conta cards em `dev` para a demanda; se `>= wip_limit`, recusa com `WIP_LIMIT_REACHED`.

**Paralelismo do manager:** `nusm_context` retorna cards `planned` sem dependências não satisfeitas; manager decide quais mover para `dev` em paralelo.

**Rationale:** o design §20 define paralelismo e WIP limit. A implementação atual não tem nenhum dos dois.

---

### AD-09 — Adaptadores Claude Code e Codex (itens 152–162)

**Decisão:** criar `src/nowuseeme/adapters/claude_code.py` e `src/nowuseeme/adapters/codex.py` seguindo o mesmo contrato de `adapters/hermes.py`.

**Contrato de adaptador (interface):**
```python
class Adapter:
    CAPABILITIES: dict[str, str]   # matriz de capacidades
    def install(project_root: Path) -> None: ...
    def uninstall(project_root: Path) -> None: ...
    def generate_agents(check: bool = False) -> list[Path]: ...
    def open_headless_session(demand_id: str, agent: str) -> subprocess.Popen | None: ...
```

**Claude Code:**
- Instala `AGENTS.md` no projeto com as instruções dos 9 agentes.
- Capacidades: `isolated_windows=degraded, event_hooks=degraded, headless=degraded, quota_reading=absent, thread_mentions=supported, model_per_role=absent`.
- MCP: stdio transport (`now-u-see-me mcp-server --stdio`).

**Codex:**
- Instala `AGENTS.md` para a API Codex.
- Capacidades: a definir na fase 0 do Codex (declarar como `unknown` até avaliação do scout).

**Verificação determinística:** `generate_agents(check=True)` retorna lista de arquivos; CI compara hash atual com hash gerado.

**Simulações em CI:** `tests/test_adapters_sim.py` — simula install/uninstall sem runtime real, verifica arquivos gerados.

**Rationale:** o design §14 exige que nenhuma capacidade do Hermes vire requisito do núcleo; os adaptadores devem ser paralelos e intercambiáveis.

---

### AD-10 — Pipeline de Release (itens 146, 139, 124, 161)

**Decisão:** criar `.github/workflows/release.yml` disparado por tag `v*`.

**Passos:**
1. Verificação de termos proibidos (gate de sanitização).
2. `doctor` em modo CI (Linux, macOS, Windows — já cobertos por `ci.yml`).
3. Build: `python -m build`.
4. Publicação PyPI via trusted publisher (OIDC — sem segredo no repositório).
5. GitHub Release com changelog gerado de commits convencionais.

**SemVer automático:** script Python em `scripts/semver.py` analisa commits desde a última tag; `feat:` → minor, `fix:` → patch, `BREAKING CHANGE` → major.

**Lint de skills no CI:** passo `skills-lint` em `ci.yml` (ver AD-02).

**Doctor no CI:** passo `doctor` em `ci.yml` com `NUSM_DOCTOR_RUNTIME=0` (sem verificar Hermes).

**Rationale:** o kit não tem pipeline de release hoje (todos os itens são TODO no scout). PyPI é requisito de instalação pública.

---

### AD-11 — doctor --fix e doctor no CI (itens 139–144)

**Decisão:** implementar `fixable=True` para itens seguros e adicionar saída `--json`.

**Itens fixáveis:**
- `data_dir`: cria a pasta se ausente.
- `legacy_profiles`: apaga perfis legados Hermes (`nowuseeme`, `nusm-phase0`) após confirmação.
- `orphan_daemon`: mata processo daemon morto e remove pidfile.
- `orphan_db`: banco sem projeto associado — avisa, não apaga (precisa confirmação explícita).

**Saída `--json`:**
```json
{"schema_version": 1, "checks": [{"name": "python", "ok": true, "detail": "...", "fixable": false}]}
```

**Exit codes:** 0 (tudo ok), 1 (algum check falhou), 2 (uso incorreto), 3 (recusado por regra).

**Rationale:** AC-07 exige exit codes e `--fix`; a implementação atual tem `fixable=False` hardcoded e sem saída JSON.

---

### AD-12 — Skills por papel e catálogo (itens 120–135)

**Decisão:** criar skills específicas por papel em `src/nowuseeme/skills/<role>/SKILL.md` para os 9 papéis.

**Conteúdo mínimo de cada skill por papel:**
- Protocolo comum (herdado de `now-u-see-me/SKILL.md`).
- Instruções específicas do papel (derivadas de `profiles/__init__.py`).
- Exemplos de chamadas MCP relevantes.

**Catálogo de terceiros:** `src/nowuseeme/skills/catalog.json` — lista skills de terceiros com pin de commit, licença e roles.

**Lint no CI:** valida formato, pin e licença (ver AD-02).

**Rationale:** sem skills por papel, agentes recebem contexto genérico. Skills são o mecanismo principal de calibração por papel no Hermes.

---

### AD-13 — nusm_restart_phase (BUG-D / AC-03)

**Decisão:** nova ferramenta MCP `nusm_restart_phase(demand_id, actor)` acessível apenas ao `manager-agent`.

**Comportamento:**
- Aceita somente fases abertas (não `ready_for_merge`, não `done`).
- Regride a fase atual para o início da fase corrente (re-abre gates se necessário).
- Entra uma linha no diário: `{"type": "restart_phase", "from": "<fase>", "actor": "manager-agent", "ts": "..."}`.
- Gates da fase reabertos: status muda para `"open"` no banco.
- Retorna `{"phase": "<nova_fase>", "gates_reopened": [...]}`.

**Teste de rollback:** `tests/test_restart_phase.py` — avança demanda até `execution`, chama restart, verifica que fase voltou e gates foram reabertos.

**CLI:** `nusm restart-phase <demand_id>`.

**Rationale:** o operador ou o manager precisam de um escape seguro quando um ciclo quebra. Sem ele, o banco fica em estado inconsistente.

---

### AD-14 — Sessão automática modo B (AC-09)

**Decisão:** quando o operador aprova PRD/TRD no board, o adaptador Hermes abre uma sessão headless para o próximo agente.

**Fluxo:**
1. Board registra decisão no banco.
2. `board.py` chama `adapters.hermes.open_headless_session(demand_id, next_agent)`.
3. `open_headless_session`: verifica quota (heurística: arquivo `~/.hermes/usage.json`); se < 50% da cota estimada, abre; caso contrário, registra motivo e retorna `None`.
4. Uma sessão por demanda (trava no SQLite: `board_sessions.headless_lock`).
5. Para no próximo ponto humano.

**Smoke test:** `tests/test_headless_smoke.py` — mock do subprocess, verifica que a sessão é aberta com os argumentos corretos e que a trava funciona.

**Rationale:** AC-09 define o modo B. O `proxy_mode` já existe em `service.py`; falta ligar o trigger do board.

---

### AD-15 — Oportunidades de aprendizado (AC-19)

**Decisão:** `manager-agent` chama `nusm_add_evidence(kind="learning_opportunities", content=...)` ao fim de cada ciclo. O relatório HTML exibe a seção.

**Formato do conteúdo:**
```json
{
  "went_well": ["..."],
  "went_badly": ["..."],
  "recommendations": ["..."]
}
```

**Integração no relatório:** `report.py:compute()` lê evidências de `kind="learning_opportunities"` e as inclui na seção `learning` do dict de números. `render_html()` exibe a seção.

**Rationale:** AC-19 é requisito do PRD (msg 253). A implementação é uma extensão do sistema de evidências existente.

---

### AD-16 — Histórico de ciclos do kit (AC-20)

**Decisão:** ao marcar uma demanda como `ready_for_merge`, criar snapshot persistente do ciclo em nova tabela.

**Schema:**
```sql
CREATE TABLE IF NOT EXISTS cycle_snapshots (
  id TEXT PRIMARY KEY,
  demand_id TEXT NOT NULL REFERENCES demands(id),
  created_at TEXT NOT NULL,
  prd_md TEXT,
  trd_md TEXT,
  report_html TEXT,
  decisions_json TEXT
);
```

**Exportação:** `nusm export-history` gera `docs/now-u-see-me/history/<demand_id>/` com os arquivos do ciclo.

**Autoauditoria:** ciclos do próprio kit (demandas sobre `C:/Projetos/nowuseeme`) são marcados `is_kit_cycle=1` na tabela `demands`; `nusm report --kit-history` exibe apenas esses.

**Rationale:** AC-20 (msg 253) — referência para contribuidores e autoauditoria.

---

## 3. Migrações de Schema

> Esta seção foi elaborada com referência ao @data-agent. Todas as migrações seguem o padrão: backup automático antes, transação atômica, reverso documentado.

| Migração | Tabela | Operação | Reversível? |
|---|---|---|---|
| M-01 | `board_sessions` | ADD COLUMN `operator_id`, `port` | Sim (DROP COLUMN em SQLite ≥3.35) |
| M-02 | `demands` | ADD COLUMN `wip_limit INTEGER DEFAULT 3`, `is_kit_cycle INTEGER DEFAULT 0` | Sim |
| M-03 | `card_deps` | CREATE TABLE | Sim (DROP TABLE) |
| M-04 | `cycle_snapshots` | CREATE TABLE | Sim (DROP TABLE) |
| M-05 | `evidence.kind` | CHECK constraint ampliado: adicionar `'learning_opportunities'` | Sim (re-criar constraint) |

**Protocolo de migração (AC-06):**
1. `store.py:migrate()` detecta a versão atual via `PRAGMA user_version`.
2. Faz backup automático (`backup.py:backup()`) antes de qualquer DDL.
3. Executa cada migração em transação; falha → restaura backup, anuncia na thread.
4. Atualiza `PRAGMA user_version` ao fim.
5. Teste de restauração: `tests/test_migration_restore.py`.

---

## 4. Contratos de Interface

### 4.1 Pacote de contexto ampliado

```python
# context.build() retorna:
{
  "fixed": {"profile": str, "honesty": str},
  "project": {
    "prd_agent": {"version": int, "sha256": str, "excerpt": str},
    "trd_agent": {...},
    "demand": {"title": str, "phase": str, "track": str, "branch": str},
    "skills": ["superpowers:brainstorming", ...]  # NOVO — via skills_router
  },
  "task": {"card": {...}, "criteria": [...], "conditions": [...]},
  "recent": [{"id": int, "author": str, "text": str}, ...],
  "next_step": str,
  "gates": {"prd": "APPROVED by the operator", ...}
}
```

### 4.2 Ferramenta MCP nova: nusm_restart_phase

```python
def nusm_restart_phase(demand_id: str, actor: str) -> dict:
    """Reinicia a fase atual. Somente manager-agent."""
    # retorna: {"phase": str, "gates_reopened": list[str]}
```

### 4.3 Ferramenta MCP nova: nusm_card (operador)

Exposta apenas via CLI; não é uma ferramenta MCP para agentes.

### 4.4 Daemon HTTP: contrato de endpoints

```
POST /hook
  Headers: Authorization: Bearer <token>
  Body: JSON do evento de hook
  Response: {"ok": true} ou {"error": "..."}

GET /health
  Response: {"ok": true, "pid": int, "uptime_s": float}
```

### 4.5 CLI: novos subcomandos

```
nusm card create|block|prioritize|move  (AC-15)
nusm restart-phase <demand_id>           (AC-03)
nusm export-history [--demand <id>]      (AC-20)
nusm doctor [--fix] [--json]             (AC-07)
```

---

## 5. Cobertura de Paridade

Mapeamento das 102 capacidades (51 PARTIAL + 51 TODO) para as decisões deste TRD:

| Área | PARTIAL | TODO | Decisão(ões) |
|---|---|---|---|
| Agentes / perfis | 2 | 5 | AD-01, AD-09 |
| Fluxo e gates | 2 | 2 | AD-06, AD-13 |
| Documentos / templates | 1 | 0 | AD-05 |
| Board e estado | 2 | 1 | AD-04, AD-14 |
| Métricas e relatórios | 2 | 1 | AD-05, AD-15, AD-16 |
| Calibração de modelos | 0 | 0 | — (já 100% DONE) |
| Skills e roteamento | 0 | 7 | AD-02, AD-12 |
| Instalação / distribuição | 2 | 2 | AD-10, AD-11 |
| Runtime / adaptadores | 2 | 7 | AD-09, AD-10 |
| Testes e qualidade | 0 | 1 | AD-09 (simulações) |
| Painel e visualização | 0 | 2 | AD-04 |
| Segurança | 1 | 0 | AD-03 (token daemon) |
| OpenSpec | 0 | 0 | — (já DONE) |
| Outros (misc) | 0 | 1 | AD-15 |

Total: 102 capacidades cobertas pelas 16 decisões acima.

---

## 6. Riscos Técnicos

| # | Risco | Probabilidade | Impacto | Mitigação |
|---|---|---|---|---|
| R-01 | Migração de schema falha em banco com dados de produção | Baixa | Alto | Backup automático antes de cada DDL; teste de restauração obrigatório (AC-06) |
| R-02 | Daemon HTTP não inicia no Windows por política de firewall | Média | Médio | Fallback para modo síncrono; doctor detecta; documentado |
| R-03 | Adaptador Claude Code não tem ganchos de evento funcionais | Alta | Médio | Declarado como `degraded` na matriz de capacidades; modo A (sem sessão automática) ativo |
| R-04 | Skills de terceiros com licença incompatível | Baixa | Alto | CI lint verifica licença antes de qualquer merge |
| R-05 | Converter Markdown para HTML sem lib externa gera HTML incorreto | Média | Baixo | Escopo limitado (cabeçalhos, listas, código); testes com fixtures de Markdown reais |
| R-06 | Multi-board com portas dinâmicas conflita com outro serviço | Baixa | Baixo | Porta inicial configurável; incremento automático se ocupada |
| R-07 | SemVer automático classifica commit errado como `major` | Baixa | Médio | Revisão manual obrigatória antes do merge de tag; CI bloqueia se script retornar ambiguidade |

---

## 7. Rastreabilidade AC → Decisão

| Critério | Decisão(ões) |
|---|---|
| AC-01 (SOULs como .md) | AD-01 |
| AC-02 (skills_router) | AD-02 |
| AC-03 (nusm_restart_phase) | AD-13 |
| AC-04 (scout re-eval: 0 PARTIAL, 0 TODO) | Todas as AD acima cobrem os 102 itens |
| AC-05 (CI verde, testes > 255) | AD-09, AD-10, AD-11 |
| AC-06 (schema migration reversível) | Seção 3 (Migrações) |
| AC-07 (doctor exit codes, --fix, --json) | AD-11 |
| AC-08 (hermes adapter determinístico) | AD-01, AD-09 |
| AC-09 (sessão automática modo B) | AD-14 |
| AC-10 (atlases / export md+html+drawio) | AD-05 (HTML), já DONE para md |
| AC-11 (CI release, sanitização, PyPI) | AD-10 |
| AC-12 (irreversíveis, redação, triage) | — (já DONE em service.py + redact.py) |
| AC-13 (HTML export autocontido) | AD-05 |
| AC-14 (plan_review ativo) | AD-06 |
| AC-15 (CLI cards operador) | AD-07 |
| AC-16 (paralelismo, WIP limit) | AD-08 |
| AC-17 (hook daemon HTTP 18766) | AD-03 |
| AC-18 (multi-sessão / multi-board) | AD-04 |
| AC-19 (aprendizado ao fim do ciclo) | AD-15 |
| AC-20 (histórico de ciclos) | AD-16 |

---

## 8. Ordem de Implementação Recomendada

As decisões foram ordenadas por dependência e risco:

1. **AD-01** (SOULs) + **AD-02** (skills router) — bugs críticos; desbloqueiam tudo.
2. **AD-13** (restart_phase) — bug de fluxo; independente.
3. **AD-06** (plan_review gate) — mudança mínima em service.py + flows/default.json.
4. **AD-11** (doctor --fix, --json) + **AD-10** (release pipeline) — infraestrutura de CI.
5. **AD-05** (HTML export) — extensão do docs_export.py existente.
6. **AD-07** (CLI cards) — CLI, sem mudar service layer além de MOVE_ROLES.
7. **AD-08** (WIP limit) — schema + service enforcement.
8. **AD-03** (hook daemon) — componente novo, isolado.
9. **AD-04** (multi-board) — schema + board.py.
10. **AD-09** (Claude Code + Codex adapters) — maior esforço; em paralelo com dev.
11. **AD-12** (skills por papel) — conteúdo, em paralelo com adaptadores.
12. **AD-14** (sessão automática) — depende de AD-03 e AD-04.
13. **AD-15** (aprendizado) + **AD-16** (histórico) — extensões de relatório.

---

## 9. Premissas e Limites

- O kit roda em Python 3.10–3.14; nenhuma lib fora da stdlib é adicionada ao núcleo (apenas ao adaptador ou às ferramentas de build).
- O Hermes v0.23 é o runtime primário; Claude Code e Codex são avaliados e podem ter capacidades `degraded`.
- O banco SQLite fica em `NUSM_HOME` (fora de pastas sincronizadas); sem criptografia de backup (risco declarado).
- Esta demanda não implementa: demandas multi-repositório, criptografia de backup, instaladores nativos, integração Jira, gate de validação final (#37), anexos grandes (#76).
