<!-- nowuseeme: kind=prd version=7 sha256=f6aa86eb53e525233ce40ee237f9935c565e9e95d559fda11de31315287b0de4 -->
# PRD — v1.0 implementation plan
## Demanda: dem_4c45a8fc7d3d | Versão 6 | Trilha: Standard

---

## 1. Contexto e Objetivo

O Now U See Me (kit) atingiu a fase de implementação completa da v1.0. A avaliação de paridade (scout-agent, dem_93816e19b7fd, mensagem 212) identificou 51 capacidades PARTIAL e 51 TODO na matriz de paridade — 102 capacidades pendentes no total. Além disso, foram identificados dois bugs críticos estruturais (BUG-SOUL, BUG-ROUTER) e dois bugs funcionais (BUG-D, BUG-B) que impedem o funcionamento correto do kit.

O objetivo desta demanda é zerar todas as pendências de paridade, corrigir os quatro bugs e implementar as capacidades adicionais aprovadas pelo operador neste ciclo, chegando a uma v1.0 completa, testada e publicável.

---

## 2. Decisões de Design Revertidas (autorizadas pelo operador)

### 2.1 — Gate de aprovação do plano (#36)
Reincluído no escopo da v1.0 e habilitado por padrão (mensagem 242). O gate plan_review (entre planning e execution) estava removido no design anterior. O operador reverteu essa decisão: o operador aprova o plano épico/task antes de qualquer card entrar em desenvolvimento.

### 2.2 — CLI do operador para cards (#73)
Reincluído no escopo da v1.0 e habilitado por padrão (mensagem 242). A decisão anterior excluía operação manual do board pelo operador. O operador reverteu: os comandos `nusm card create/block/prioritize/move` são entregues nesta versão.

### 2.3 — Painel multi-sessão/multi-board (#174)
Reincluído no escopo da v1.0 (mensagem 249). Suporte a múltiplos operadores por instalação e múltiplos boards ativos simultaneamente, com isolamento de sessão.

### 2.4 — Oportunidades de aprendizado para o operador (#133)
Reincluído no escopo da v1.0 (mensagem 253). Ao fim de cada ciclo, o manager-agent identifica padrões e sugere melhorias ao operador.

### 2.5 — Documentação histórica dos ciclos do kit (#188)
Reincluído no escopo da v1.0 (mensagem 253). Registro persistente dos ciclos reais executados (PRD, TRD, relatório, decisões) como referência para contribuidores e para auto-auditoria do kit.

---

## 3. Escopo da v1.0

### 3.1 — Paridade completa
Zerar todas as 51 capacidades PARTIAL e 51 TODO identificadas na avaliação de paridade (scout-agent, dem_93816e19b7fd, mensagem 212). Cobertura por área: agentes/perfis, fluxo/gates, docs/templates, board, métricas, model-calibration, skills/roteamento, install/dist, runtime/adapters, testes, painel/viz, segurança, openspec, misc.

### 3.2 — Bugs críticos

**BUG-SOUL (crítico):** Os SOULs dos 9 agentes são gerados dinamicamente a partir de dicionários Python e instalados fora do repositório — não existem como arquivos `.md` versionados em `src/nowuseeme/profiles/souls/`. Isso impede auditoria, rastreamento no git e contribuição. A v1.0 cria os 9 arquivos `.md`, garante geração determinística e verifica em CI que `render(agent) == arquivo em disco`.

**BUG-ROUTER (crítico):** As 13 skills em `src/nowuseeme/skills/` (commit 4b93554) nunca chegam aos agentes porque o roteador determinístico de skills (parity #122) não existe. A v1.0 implementa `src/nowuseeme/skills_router.py` com integração ao `nusm_context`, entregando as skills corretas por papel/tipo de card.

### 3.3 — Bugs funcionais

**BUG-D:** `nusm_restart_phase` não existe como comando MCP nem CLI. A v1.0 implementa essa operação (somente para manager-agent, apenas fases abertas, com entrada no journal).

**BUG-B:** Incluído na cobertura geral de paridade.

### 3.4 — Hook em processo persistente
O `hook_client` passa a iniciar e manter um daemon HTTP local (stdlib Python, porta 18766) como ponto de entrada único para todos os hooks da sessão. Elimina o overhead de inicialização de processo por hook (~50 ms), reduzindo a latência para ~2 ms. O daemon autentica requisições com token de sessão, mantém conexão SQLite persistente, encerra após 30 min de inatividade e é multiplataforma (Linux, macOS, Windows). Iniciado automaticamente pelo `hook_client` via `Popen` com `start_new_session=True`, gerenciado por pidfile.

### 3.5 — Painel multi-sessão/multi-board
A instalação passa a suportar múltiplos operadores por instalação e múltiplos boards (projetos/demandas) ativos simultaneamente. As sessões são isoladas (sem vazamento de contexto entre operadores). Um painel de navegação exibe o estado de todos os boards ativos.

### 3.6 — Oportunidades de aprendizado para o operador
Ao fim de cada ciclo, o manager-agent analisa o histórico e identifica padrões: o que correu bem, o que correu mal, e o que mudar na próxima demanda. Essa análise é apresentada ao operador como sugestões concretas de melhoria de processo.

### 3.7 — Documentação histórica dos ciclos do kit
Registro persistente dos ciclos reais executados pelo próprio kit (PRD, TRD, relatório de ciclo, decisões-chave) armazenado de forma estruturada como referência para contribuidores e para o kit se auto-auditar em demandas futuras.

---

## 4. Fora do Escopo — 14 itens

Eram 19 itens fora de escopo na matriz de paridade. Foram reincluídos: #36, #73, #174, #133 e #188 (5 itens), restando 14 itens explicitamente excluídos desta versão:

- **#37** — gate de validação final (stays out; operador decidiu na mensagem 249)
- **#76** — anexos grandes no SQLite (stays out; operador decidiu na mensagem 249)
- 12 outros itens removidos propositalmente identificados na avaliação de paridade (dem_93816e19b7fd)

Também permanecem fora desta demanda: dados pessoais de usuários finais (PII), autenticação de identidade, integração com Jira, registro privado de pacotes, mecânicas de RPG, 5 demandas de validação real identificadas na paridade, e paralelização do launcher de processos.

---

## 5. Critérios de Aceite

**AC-01 — SOULs versionados:**
9 arquivos `.md` em `src/nowuseeme/profiles/souls/<agente>.md` presentes no repositório; CI verifica que `render(agente) == arquivo`; adapter hermes instala a partir dos arquivos, não de geração em runtime.

**AC-02 — Roteador de skills:**
`src/nowuseeme/skills_router.py` implementado; `nusm_context` entrega as skills corretas por papel do assignee e tipo de card; lint passa em CI.

**AC-03 — nusm_restart_phase:**
Comando MCP + CLI disponível; restrito ao manager-agent; funciona apenas em fases abertas; gera entrada no journal; teste de rollback passa.

**AC-04 — Paridade zerada:**
Card de reavaliação do scout confirma 0 PARTIAL e 0 TODO na matriz de paridade.

**AC-05 — CI verde multiplataforma:**
CI verde em Linux/Windows/macOS × Python 3.10/3.13; contagem de testes > 255; sem regressão em relação à versão anterior.

**AC-06 — Migração de schema segura:**
Cada migração de schema implementa: (a) passo reversível com rollback testado, (b) backup automático antes da migração, (c) critério de restauração verificado em CI; data-agent participa do design.

**AC-07 — Doctor aprimorado:**
`doctor` detecta problemas de python/git/runtime/perms/banco orphan; `doctor --fix` corrige itens seguros automaticamente; exit codes 0/1/2/3 documentados e testados em CI.

**AC-08 — Adapter hermes determinístico:**
Adapter gera configuração de agentes deterministicamente (flag `--check` disponível); não sobrescreve configuração existente sem backup prévio; smoke test MCP stdio passa.

**AC-09 — Auto-sessão modo B:**
Modo B disparado por decisão do board; reserva de quota + lock de demanda; smoke test headless passa.

**AC-10 — Atlas de projeto:**
2 atlases por projeto (regras de negócio + dependências técnicas); exportação md+html+drawio; armazenados por projeto; reutilizados entre demandas.

**AC-11 — Publicação e release:**
GitHub Actions com semver; gate de sanitização em CI; canais PyPI + GitHub Releases; verificação de termos proibidos antes da publicação.

**AC-12 — Segurança de dados:**
Lista de ações irreversíveis documentada; redação de segredos antes de escrita no banco; triagem de secret-scan com aceite registrado.

**AC-13 — Exportação HTML de documentos humanos:**
PRD, TRD, summary e relatório de ciclo exportados como HTML autocontido (sem dependências externas, sem CDN, sem fontes remotas); renderizável em qualquer browser moderno; visual adequado para leitura humana; Markdown permanece para agentes e versionamento; mesmo padrão do `report.py` estendido para os demais documentos.

**AC-14 — Gate plan_review ativo por padrão:**
Gate plan_review habilitado por padrão; o operador aprova o plano antes de qualquer card entrar em desenvolvimento; `nusm_decide` obrigatório; movimentação de card recusada enquanto gate estiver pendente; fluxo documentado.

**AC-15 — CLI do operador para cards:**
Comandos `nusm card create/block/prioritize/move` disponíveis para o operador; validam as regras de movimentação existentes; help text; testes de integração para os 4 subcomandos; movimentos inválidos rejeitados com mensagem clara.

**AC-16 — Paralelismo gerenciado pelo manager:**
Manager-agent orquestra tasks independentes em paralelo; WIP limit configurável por demanda e global; comportamento documentado e testado.

**AC-17 — Hook daemon persistente:**
`hook_client` inicia automaticamente daemon HTTP local porta 18766 (stdlib apenas, sem dependências externas) quando não está em execução (`Popen start_new_session=True`, pidfile); autenticação por token de sessão; conexão SQLite persistente durante ciclo de vida do daemon; idle timeout de 30 minutos; latência de hook ≤ 2 ms em operação normal (vs. ~50 ms sem daemon); `doctor` detecta estado do daemon e `doctor --fix` o reinicia; comportamento verificado em Linux, macOS e Windows.

**AC-18 — Multi-sessão/multi-board:**
Instalação suporta múltiplos operadores por instalação e múltiplos boards (projetos/demandas) ativos simultaneamente; sessões são isoladas (sem vazamento de contexto entre operadores); painel de navegação exibe estado de todos os boards ativos; testes de isolamento entre sessões passam; documentado no TRD.

**AC-19 — Oportunidades de aprendizado para o operador:**
Ao fim de cada ciclo, o manager-agent analisa o histórico do ciclo e apresenta ao operador um resumo estruturado: o que correu bem, o que correu mal e sugestões concretas de melhoria para a próxima demanda; a análise é registrada no thread da demanda e acessível no board.

**AC-20 — Documentação histórica dos ciclos do kit:**
Registro persistente dos ciclos reais executados pelo próprio kit (PRD, TRD, relatório de ciclo, decisões-chave) armazenado de forma estruturada no repositório ou banco de dados do kit; acessível para consulta por contribuidores e pelo próprio kit em demandas futuras; formato legível por humanos e por agentes.

---

## 6. Riscos

| Risco | Probabilidade | Impacto | Mitigação |
|---|---|---|---|
| Migração de schema em produção quebra dados | Média | Alto | AC-06: backup automático + rollback testado |
| Skills_router introduz incompatibilidade de papel/card | Alta | Alto | TRD obrigatório + testes de integração por papel |
| Drift de SOUL (arquivo .md diverge de runtime) | Alta | Médio | CI verifica render==arquivo a cada commit |
| Regressão nos 255+ testes existentes | Média | Médio | CI multiplataforma bloqueia merge |
| Hook daemon instável (crash, porta ocupada) | Média | Médio | pidfile + auto-restart + testes de lifecycle cross-platform |
| Isolamento de sessão incompleto no multi-board | Média | Alto | Testes de isolamento + revisão de segurança (security-agent) |

---

## 7. Dependências Externas

- architect-agent: TRD obrigatório para hook daemon (AC-17), multi-board (AC-18) e skills_router (AC-02)
- security-agent: revisão do token de sessão do daemon e isolamento de sessão multi-board
- scout-agent: reavaliação de paridade após implementação (AC-04)

---

*PRD versão 6 — dem_4c45a8fc7d3d — 20 critérios de aceite (AC-01 a AC-20) — 14 itens fora de escopo*