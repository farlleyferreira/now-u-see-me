# Now U See Me — Matriz de paridade com o `ai-dev-team-v1.0.0`

> Status: rascunho para revisão do operador · 2026-12-26 · revisado em 2026-12-28 (reversões do operador, msgs 242/249/253)
> Compara cada capacidade do kit original (referência local, somente leitura) com o design em `2026-12-26-now-u-see-me-design.md`.
> Critério de "v1.0 superior" (§2 do design): nenhuma capacidade perdida sem decisão registrada + as melhorias listadas abaixo.

## Como ler

- **mantida** — o design preserva a capacidade com o mesmo sentido.
- **melhorada** — o design preserva e amplia ou reformula a capacidade. (ADR→TRD não entra aqui: está como remoção com substituto.)
- **removida de propósito** — o design remove explicitamente (referências corporativas, acoplamento ao Hermes, ADR substituído por TRD, gates que o design eliminou, relatório periódico).
- **A DECIDIR** — status usado no primeiro levantamento; todas as linhas foram resolvidas. *(operador)* = decisão sua; *(assistente)* = escolha do assistente, corrigível.
- Caminhos do original são relativos à raiz do kit. Seções `§` referem-se ao documento de design. Nomes de empresas foram trocados por "referências corporativas".

## Matriz por área

### Agentes e perfis

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 1 | Time de papéis com responsabilidade separada (quem escreve PRD não implementa; quem implementa não verifica) | `souls/*.md; skills/common/dev-team-protocol/SKILL.md §Papeis` | melhorada | §5 — 9 agentes, dev "não arbitra", QA/segurança separados |
| 2 | Produto: entrevista até não sobrar ambiguidade, uma pergunta por vez; demanda sempre vem do operador | `souls/produto.md` | mantida | §5 product-agent; §6.1 |
| 3 | Produto: pesquisa externa (web/ecossistema) para fundamentar o PRD | `souls/produto.md (via skills de citação no acervo local)` | melhorada | §5 product-agent pesquisa web/ecossistema livre; mapa de oportunidades |
| 4 | Produto valida a entrega contra o PRD | `dev-team-protocol §Fluxo canônico (validação da entrega)` | mantida | §5 product-agent; §6.2 validação final |
| 5 | Scout: recon somente leitura com evidência path:linha + data/SHA | `souls/scout.md; templates/recon.md; skills/scout/recon-playbook` | mantida | §5 scout-agent (arquivo:linha + SHA) |
| 6 | Scout: orçamento de ferramentas, TL;DR e memória de navegação do repositório entre recons | `skills/scout/recon-playbook; souls/scout.md (notebook de navegação)` | mantida *(assistente)* | Sugestão adotada: guardar memória de navegação do projeto no SQLite (§12 "memória é o banco") |
| 7 | Scout: análise de impacto da solução (o que toca, quais projetos) | `souls/scout.md §Loop de análises` | melhorada | §5 avaliação da demanda C/I/R; §7 lista de impacto orienta regressão |
| 8 | Arquiteto: decisões de interface com alternativas e consequências | `souls/arquiteto.md; templates/adr.md` | melhorada | §5 TRD: interfaces, contratos, trade-offs com racional |
| 9 | Arquiteto re-verifica premissas do recon contra o código vivo antes de fundamentar o design | `dev-team-protocol §Fluxo de artefatos (recon pinado)` | mantida *(assistente)* | Sugestão adotada: TRD cita SHA do recon e exige revalidação se HEAD mudou |
| 10 | Arquiteto: stress-test de decisões (pré-mortem / júri) | `souls/arquiteto.md (skills externas the-fool/the-jury)` | mantida *(assistente)* | Sugestão adotada: seção opcional de pré-mortem no TRD em trilha reforçada |
| 11 | Planner: tasks com critério verificável, evidência esperada e pointers do recon | `souls/planner.md; templates/card-task.md` | mantida | §5 planner-agent; §9.1 cards com critérios e evidências |
| 12 | Planner decide interfaces/formatos no plano (cards irmãos não se enxergam) | `souls/planner.md` | melhorada | §5 contratos vêm do TRD; §12 pacote da tarefa inclui contratos |
| 13 | Dev: implementa conforme design aprovado; dúvida bloqueia em vez de chutar | `souls/dev.md` | melhorada | §5 developer-agent para o trecho e menciona manager+architect (e product se afeta escopo); §6.3 |
| 14 | Dev: verifica antes de entregar (build, testes, checks do repo) | `souls/dev.md; skills/dev/delivery-evidence` | mantida | §5/§6.2 entrega por task → segurança → QA com evidência |
| 15 | QA: verificação por execução, saída crua, tabela critério→resultado | `souls/qa.md; skills/qa/verification-evidence` | mantida | §5 qa-agent com evidência no commit declarado |
| 16 | QA verifica o commit declarado no handoff, nunca a main | `dev-team-protocol §Fluxo canônico item 7` | mantida | §5 qa-agent "commit declarado" |
| 17 | QA: loop dev↔QA até corrigir; não escreve teste que "passa sempre" | `souls/qa.md` | mantida | §6.2 bug → dev → retest; §6.3 |
| 18 | QA co-desenha a estratégia de testes com o arquiteto antes de implementar | `souls/qa.md §Loop de análises` | mantida *(assistente)* | Sugestão adotada: seção "estratégia de verificação" no TRD-agente, assinada pelo qa-agent |
| 19 | Segurança: classifica dados e levanta requisitos no kickoff | `souls/seguranca.md` | melhorada | §5 threat model em par; §6.4 risco de dados força trilha padrão |
| 20 | Segurança: abre remediação com evidência (path:linha, severidade); não implementa | `souls/seguranca.md` | melhorada | §5/§6.3 problema → dev; melhoria → reportada |
| 21 | Manager: mede WIP, cycle/lead time, fila, retries, bloqueios a partir do banco | `souls/manager.md; skills/manager/board-metrics` | melhorada | §5 manager mede com números do banco; §10 |
| 22 | Manager: viabilidade de execução e nº de devs que a solução exige (loop do design) | `souls/manager.md §Loop do design` | mantida *(assistente)* | Sugestão adotada: manager anexa estimativa de capacidade/paralelismo ao TRD antes do gate 2 |
| 23 | Manager não executa trabalho técnico nem mexe em escopo/aceite/gates | `souls/manager.md §Não faça` | melhorada | §5 manager; anti-goal "interface que contorna gate" (§2) |
| 24 | Guardrail de honestidade inviolável (não inventar; "não sei" + o que falta; reportar o que aconteceu) | `souls/*.md §Honestidade; dev-team-protocol §Honestidade` | melhorada | §5 honestidade transversal; §2 anti-goals; §10 afirmações verificadas medem |
| 25 | Voz "caveman" no chat (terso) e prosa plena em artefatos; avisos de segurança em parágrafo pleno | `souls/*.md §Voz; skills/*/caveman*` | mantida *(assistente)* | Sugestão adotada: manter como regra de estilo opcional por papel (reduz tokens, §12) |
| 26 | Reasoning/esforço por papel (alto para quem decide/verifica, baixo para quem varre) | `README §O workflow; scripts/install-profiles.sh` | mantida *(assistente)* | Sugestão adotada: incluir esforço na matriz de modelo por papel quando o runtime suportar |
| 27 | Modelo fixado por papel (pins) | `providers/*.conf; adapters/claude-code/gen-agents.py --profile` | mantida | §5 manager: modelo por papel; §10 calibração |
| 28 | Perfil de provider com credencial/endpoint corporativo | `providers/ (perfil corporativo)` | removida de propósito | §3 sem referências corporativas e sem credenciais de terceiros |
| 29 | Perfis de provider genéricos (base_url, api_mode, headers) trocáveis sem editar o kit | `providers/example.conf, openai-compat.conf; openspec/specs/provider-perfil` | mantida *(assistente)* | Sugestão adotada: delegar provider ao runtime (§14) e guardar só o mapa papel→modelo |

### Fluxo e gates

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 30 | Comando único de kickoff ("hora do show" / /hora-do-show) | `bundles/hora-do-show.yaml; skills/common/start-cycle; adapters/claude-code/commands/hora-do-show.md` | melhorada | §6.1 /now-u-see-me abre demanda numa thread |
| 31 | Pergunta o alvo quando não está claro (não cria card no vácuo) | `skills/common/start-cycle §2` | melhorada | §6.1 projeto existente sinalizado em linguagem natural; §5 lacuna → perguntar |
| 32 | Bootstrap do ciclo (board, projeto vinculado, trust de skills, cadeia de cards) | `scripts/start-cycle.sh` | melhorada | §6.1 sem operar board; estado criado pelo núcleo no SQLite (§11.1) |
| 33 | Kickoff headless (sem TTY) | `scripts/kickoff-headless.sh` | melhorada | §13 sessão automática modo B (comando por adaptador = builder) |
| 34 | Gate humano de definição da demanda/PRD | `dev-team-protocol §Gates; souls/produto.md` | mantida | §6.2 GATE HUMANO 1 |
| 35 | Gate humano de validação do design (Tech/Design Doc) | `dev-team-protocol §Gates (M/G)` | melhorada | §6.2 GATE HUMANO 2: aprovar TRD (+ threat model) |
| 36 | Gate humano de aprovação do plano | `README §Como funciona` | mantida *(operador)* | Reversão por decisão do operador (msg 242): gate `plan_review` ativo por padrão entre planejamento e execução (AD-06, AC-14); aprovação do operador via `nusm_decide` antes de qualquer card ir para dev |
| 37 | Gate humano de validação da entrega (aceite final com relatório) | `dev-team-protocol §Fluxo canônico item 5` | removida de propósito | §6.2 Fim: "Não há aceite final adicional"; relatório de ciclo continua |
| 38 | Triagem P/M/G que regula validação humana a jusante | `dev-team-protocol §Fluxo canônico item 2` | melhorada | §6.4 trilhas enxuta/padrão/reforçada; piso por risco de dados/segurança |
| 39 | PRD e Tech Doc sempre existem (leves em P); triagem regula validação, não existência | `souls/produto.md; souls/arquiteto.md` | melhorada | §6.4 trilha enxuta: 1 resumo (PRD resumido + plano) e uma aprovação |
| 40 | Loop de análises antes de congelar (scout, segurança, QA, manager) | `dev-team-protocol §Fluxo canônico item 3` | melhorada *(assistente)* | §6.2: scout avalia a demanda, segurança faz threat model, data-agent; QA assina a estratégia de verificação e manager anexa capacidade ao TRD antes do gate 2 (§20) |
| 41 | Gate de segurança (GATE-SEC) por gatilhos objetivos (auth, PII, pagamento, superfície externa, segredos, deps, infra) | `skills/seguranca/gate-sec-triggers` | melhorada | §5 varredura ao fim de cada entrega; §6.4 risco de dados/segurança força trilha padrão |
| 42 | Gate de fase do QA: critérios da fase + regressão antes de liberar a próxima | `templates/card-gate.md; souls/qa.md` | melhorada | §5/§6.2 QA por task; §7 lista de impacto guia regressão; retest da versão combinada |
| 43 | Gate executa merge --no-ff na branch do ciclo e reroda o critério no estado mergeado | `dev-team-protocol §Fluxo canônico item 7` | melhorada *(operador)* | Branch por demanda integra as tasks + reteste combinado; entrega = branch local pronta (design §6.5) |
| 44 | Nada direto na main; ciclo em branch; nunca push; merge e tag são atos humanos | `README §Como funciona; templates/card-task.md` | mantida *(operador)* | Agentes nunca commitam na principal e nunca dão push; push/PR/merge são do operador (§6.5) |
| 45 | Isolamento por worktree para cada card de dev (paralelos não colidem) | `dev-team-protocol (convenção de workspace); skills/planner/task-dependencies` | mantida *(operador)* | Worktree/branch por task, gerida pelo núcleo (§6.5) |
| 46 | Aprovação de gate com restrição propagada ao artefato, ao card seguinte e aos cards de implementação | `dev-team-protocol §Gate aprovado com restrição` | mantida *(assistente)* | Sugestão adotada: aprovação aceita condição, gravada no banco e injetada no pacote de contexto (§12) |
| 47 | Escalação: bloqueio com pergunta objetiva; 1 bloqueio por decisão; 2 falhas iguais → bloqueia e pergunta | `dev-team-protocol §Escalação/§Anti-loop` | mantida *(assistente)* | Sugestão adotada: limite de retentativas por task gravado e exibido |
| 48 | Destino de bug/melhoria/premissa quebrada | `souls/qa.md; souls/seguranca.md; dev-team-protocol` | melhorada | §6.3 tabela de destinos explícita |
| 49 | Manager paraleliza devolvendo plano (não cria cards em duplicidade) | `dev-team-protocol §Delegação` | melhorada | §5 manager paraleliza dev e QA em tasks independentes; núcleo cria o estado |
| 50 | Admissão: cards nascem em ondas ≤3; fila pronta ≥N; WIP caps | `souls/planner.md; souls/manager.md` | mantida *(assistente)* | Sugestão adotada: limite configurável de tasks em paralelo por demanda |
| 51 | Watchdog da fila humana (SLA ≤8h úteis, lembrete 1x/dia, lote ≤3) | `souls/manager.md; dev-team-protocol item 5` | mantida *(assistente)* | Sugestão adotada: lembrete opcional na thread, sem auto-desbloqueio |
| 52 | Modo deliberação: "como podemos X?" → uma proposta por vez, nada aplicado sem aprovação | `dev-team-protocol §Propostas` | melhorada | §10 propostas do manager (evidência, efeito, custo de errar; nada aplicado sem aprovação) |
| 53 | Itens em aberto em linguagem clara (sem codinomes D1/A3) | `dev-team-protocol §Anti-loop, idioma` | mantida | §6.3 operador recebe o que mudou, evidência, o que decidir |
| 54 | Encerramento: "pronto para merge" com o que foi testado, riscos e como reverter | `skills/common/start-cycle §6; dev-team-protocol (descrição de MR como entregável)` | melhorada | §6.2 Fim [decidido] |
| 55 | Entrada a partir de épico/ticket do Jira (ler, desdobrar, assinar "Solicitado por") | `skills/common/start-cycle §Entrada via Jira; skills/produto/jira-cli` | removida de propósito | §2 non-goal: integração embutida com Jira; §9.2 espelho só de ida via MCP do usuário |
| 56 | Steering de agente vivo por comentário/orientação direta à sessão | `dev-team-protocol item 16; openspec/specs/kanban-orientacao-direta` | melhorada | §6.1/§6.2 operador intervém na thread a qualquer momento |

### Documentos e templates

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 57 | PRD duplo (humano + agente) da mesma fonte | `souls/produto.md; templates/prd.md` | melhorada | §8 versionado no SQLite + exportado; correções propagam aos espelhos |
| 58 | Checklist pré-gate do PRD (decisões pendentes respondíveis, ≤120 linhas, critérios com entrada/saída) | `skills/produto/prd-gate-checklist` | mantida *(assistente)* | Sugestão adotada: validação estrutural do PRD por código antes do gate 1 |
| 59 | Tech/Design Doc duplo (humano + agente) | `souls/arquiteto.md; skills/arquiteto/create-technical-design-doc` | melhorada | §5/§8 TRD humano + TRD-agente, profundidade ∝ complexidade |
| 60 | ADR como artefato de decisão | `templates/adr.md; skills/arquiteto/adr-human-review; docs/adr/*` | removida de propósito | §5 TRD substitui o ADR |
| 61 | Threat model (STRIDE-lite, fronteiras, mitigações→requisitos, aceites) | `templates/threat.md; docs/security/*` | melhorada | §5/§8 threat model humano + agente, em par; completo na trilha reforçada |
| 62 | Plano com fases, dependências, riscos e rastreabilidade Rn→Tn | `templates/plan.md; docs/plan/*` | melhorada | §5 épico > task > subtask; §2 critérios rastreados do PRD/TRD até o QA |
| 63 | Template de card de task e de gate | `templates/card-task.md; templates/card-gate.md` | melhorada | §9.1 cards com critérios, evidências, histórico; formato = builder (§18) |
| 64 | Template de recon (achados, padrões, integrações, dívidas, perguntas) | `templates/recon.md; docs/context/*` | melhorada | §5/§8 atlas de regras de negócio + atlas de dependências técnicas + avaliação da demanda |
| 65 | Template AGENTS.md de contexto do repositório (comandos, convenções, regras) | `templates/AGENTS.md` | mantida *(assistente)* | Sugestão adotada: gerar resumo de projeto no banco e, opcionalmente, exportar AGENTS.md |
| 66 | Templates de relatório e de indicadores (alvos, política de escalonamento) | `templates/report.md; templates/indicadores.md` | melhorada | §10 seções do relatório de ciclo |
| 67 | Artefatos em pt-BR para humanos; código/comentários em EN | `dev-team-protocol §Idioma` | melhorada *(operador)* | Kit só em inglês (perfis, templates, avisos, docs exportados); agentes respondem ao operador no idioma dele (§3, decisão do assistente sobre a conversa) |
| 68 | Artefatos versionados no repositório do projeto (docs/prd, docs/adr, docs/plan…) | `dev-team-protocol §Fluxo de artefatos` | melhorada | §8 fonte no SQLite; export em docs/now-u-see-me/<demanda>/; edição reimportada como versão; divergência avisada |
| 69 | Entregável compartilhável entre times (formato chat, "Enviar para", pontos a confirmar por dono) | `skills/common/dev-team-protocol/references/share-ready-deliverable.md` | mantida *(assistente)* | Sugestão adotada: §10 página estática já cobre compartilhamento; avaliar template de resumo |

### Board e estado

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 70 | Board Kanban durável em SQLite (cards, dependências, eventos, runs) | `board/schema.sql; board/store.py; motor do Hermes` | melhorada | §9.1/§11.1 banco único do Now U See Me, escrito do zero |
| 71 | Escritor único com BEGIN IMMEDIATE e vocabulário fechado de estados/eventos | `board/store.py` | mantida *(assistente)* | Sugestão adotada: manter escritor único + vocabulário fechado de transições |
| 72 | 12 ferramentas de worker (show, comment, heartbeat, block, complete, request_review/changes, create, link, attach…) | `board/tools.py; adapters/claude-code/mcp/kanban_server.py` | melhorada | §12 repasse gravado; §11.3 checkpoints; §12 ferramenta MCP de contexto (superfície concreta = builder) |
| 73 | CLI de operador para manipular cards (create, block, link, attach, owner) | `board/cli.py` | mantida *(operador)* | Reversão por decisão do operador (msg 242): CLI de operador `nusm card create\|block\|prioritize\|move` (AD-07, AC-15); valida as regras de movimentação existentes |
| 74 | Ciclo de vida todo→ready→running→(blocked)→review→done | `README §Ciclo de vida; board/store.py` | melhorada | §9.1 colunas por fase (dev → segurança → QA → validação) |
| 75 | Handoff pai→filho (summary + metadata do pai chegam ao filho) | `dev-team-protocol §Kanban item 5` | melhorada | §12 repasse estruturado obrigatório; manager cobra repasse incompleto |
| 76 | Anexos grandes como arquivo em disco + metadado (não blob no SQLite) | `board/store.py; dev-team-protocol item 4` | removida de propósito *(operador)* | Tudo no SQLite, inclusive evidências grandes, comprimidas (zlib) e com limite de tamanho (§11.1) |
| 77 | Dispatcher com claim TTL, contador de falhas (limite 2 → gave_up), cooldown de rate-limit, promoção por pai | `board/runner.py` | mantida *(assistente)* | Sugestão adotada: política de retentativa e cooldown no núcleo |
| 78 | Heartbeat/liveness via hooks do runtime | `adapters/claude-code/hooks/board-hook.sh` | melhorada | §11.3 checkpoints capturados pelo adaptador; fallback checkpoint manual |
| 79 | Toque auditado em card travado (retry / continuar / verificar-artefatos) com limites e evento dedicado | `board/toque.py; openspec/specs/kanban-destravar, kanban-auditoria-toque; ADR-destravar-agente` | mantida *(assistente)* | Sugestão adotada: comando de destravar pela thread, auditado no banco, com limites |
| 80 | Diagnóstico somente leitura de card travado (limiar de parado, sem segredos) | `openspec/specs/kanban-diagnostico-travado` | mantida *(assistente)* | Sugestão adotada: board/doctor indicam task parada há X com causa provável |
| 81 | Notificação ao operador fora da sessão, com recibo durável e idempotente | `board/notify.py; openspec/specs/observacao-portavel` | mantida *(assistente)* | Sugestão adotada: notificação opcional via MCP do runtime |
| 82 | Detecção de card parado cujo MR já mergeou (stale) | `scripts/board-stale-check.py` | mantida *(assistente)* | Sugestão adotada: detectar demanda cujo alvo já foi integrado e avisar |
| 83 | Recuperação de artefatos perdidos a partir do banco de sessão do runtime | `dev-team-protocol/references/recover-lost-artifacts.md` | melhorada | §11.3 diário de redundância + checkpoints; §11.4 backup |
| 84 | Vários boards/iniciativas e arquivamento de board | `skills/common/start-cycle §6; scripts/team-health.py` | melhorada | §11.1 um banco, projetos por identificador; demandas por projeto |
| 85 | Board sandbox isolado para testes de ponta a ponta | `scripts/kanban-sandbox.sh` | mantida *(assistente)* | Sugestão adotada: caminho de banco configurável (§11.1) usado como sandbox nos testes |
| 86 | Auditar claim pelo banco, não pela notificação | `dev-team-protocol §Critérios de aceite` | melhorada | §10 afirmações verificadas conferidas por Python |

### Métricas e relatórios

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 87 | Números 100% do banco, zero LLM; ninguém edita número à mão | `scripts/team-health.py; skills/manager/team-health` | mantida | §2/§10 princípios herdados |
| 88 | "—" quando falta dado + o que falta instrumentar | `skills/manager/board-metrics; team-health` | mantida | §10 princípios |
| 89 | Agregado = pool de brutos (Σnum/Σden), nunca média de médias | `team-health-metrics.md; team-health.py` | mantida | §10 princípios |
| 90 | Falha operacional separada de falha de qualidade (CFR operacional) | `team-health-metrics.md §Separar operação × qualidade` | mantida | §10 princípios |
| 91 | DORA adaptado (5 métricas) | `team-health.py` | melhorada | §10 DORA adaptado; produção marcada "fora do alcance do kit", não zero |
| 92 | Flow Framework: funil dependência · fila · execução · espera humana | `team-health-metrics.md` | mantida | §10 seção fluxo |
| 93 | SPACE adaptado a agentes (bem-estar da frota, atividade, comunicação) | `team-health-metrics.md` | mantida | §10 cobertura SPACE |
| 94 | Percentis p50/p80/p90/p95 por fase e agente | `team-health.py; dev-team-protocol §Saúde` | mantida | §10 desempenho |
| 95 | Cycle time, retries/loops, WIP, capacidade por perfil | `skills/manager/board-metrics` | melhorada | §10 desempenho/fluxo; §11.1 execuções com retrabalho |
| 96 | First-pass yield do QA (entregas sem rejeição) | `skills/manager/board-metrics; souls/qa.md` | mantida *(assistente)* | Sugestão adotada: incluir FPY nas seções de desempenho |
| 97 | Previsibilidade: estimativa P/M/G ou duração no card × realizado, metas calibráveis | `dev-team-protocol item 10; team-health.py EST_TARGETS` | mantida *(assistente)* | Sugestão adotada: manter estimativa de duração por task para previsibilidade |
| 98 | Repositórios tocados (workspaces + sessões) | `team-health.py §Repositórios tocados` | melhorada | §10 previsto pelo scout × diff real |
| 99 | Tendência (série diária/7d) | `team-health.py` | mantida | §10 tendência só na página local |
| 100 | Custo por card/membro (estimado, marcado como tal) | `team-health.py; board-metrics §Custo` | mantida | §10 custo estimado marcado; §13 custo da sessão automática separado |
| 101 | Autonomia: toques/intervenções do operador | `team-health-metrics.md §Autonomia & operador` | mantida | §10 autonomia (intervenções, tempo de resposta) |
| 102 | Glossário com fórmula e tooltips | `team-health.py; team-health-metrics.md` | mantida | §10 glossário + metodologia |
| 103 | Página de saúde por iniciativa, por membro e visão Geral | `team-health.py (health.html, health-<slug>.html, health.json)` | melhorada | §10 três visões: thread, página local estática, relatório de ciclo |
| 104 | Página com veredito bem/mal + faixas coloridas vs expectativa calibrável | `dev-team-protocol §Saúde do time` | mantida *(assistente)* | Sugestão adotada: limites de expectativa configuráveis na página local |
| 105 | Viz JS vendorizada com SHA pinado + fallback estático | `dev-team-protocol §Saúde do time` | melhorada | §10 página estática sem servidor e sem JS de terceiros |
| 106 | Sanitização de caminhos absolutos em saídas compartilhadas | `dev-team-protocol §Saúde do time; export-dist.sh` | mantida | §10 caminhos pessoais ocultados |
| 107 | Excluir boards de teste das métricas; incluir arquivados | `team-health.py (denylist)` | mantida *(assistente)* | Sugestão adotada: marcar demandas de teste para exclusão das métricas |
| 108 | Relatório de fechamento de ciclo (Pulse/INDICADORES) obrigatório | `dev-team-protocol item 8; skills/manager/board-metrics` | melhorada | §10 relatório de ciclo, inclusive para demanda cancelada |
| 109 | Pulse diário e review semanal | `souls/manager.md` | removida de propósito | §10 "Sem relatório periódico" |
| 110 | Relatório de saúde das skills (uso, lições, fusão/aposentadoria) | `souls/manager.md (SKILL-HEALTH)` | mantida *(assistente)* | Relatório de saúde das skills (uso, lições, propostas de fusão/aposentadoria) entra no relatório do manager (§20) |
| 111 | Melhoria contínua: manager aplica ajustes dentro da política; estruturais com dados | `souls/manager.md` | melhorada | §10 nada aplicado sem aprovação; análise do manager cita números |
| 112 | Diagnóstico de cauda de lead (forense) | `team-health-metrics.md §Diagnóstico de cauda` | mantida *(assistente)* | Sugestão adotada: anexo do relatório para p95 fora da faixa |

### Calibração de modelos e custo

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 113 | Calibração de modelos por papel com evidência dos ciclos, review-first, aplica só o aprovado | `skills/manager/model-calibration; scripts/model-health.py` | mantida | §5 manager modelo por papel; §10 seção calibração de modelos |
| 114 | Critérios de troca: upgrade por retries/rejeições, downgrade por custo sem ganho, papel crítico prioriza qualidade | `skills/manager/model-calibration §2` | mantida *(assistente)* | Sugestão adotada: documentar critérios na análise do manager |
| 115 | Quebra de correlação: dev e QA em famílias de modelo diferentes | `skills/manager/model-calibration §2.5` | mantida *(assistente)* | Sugestão adotada: recomendação padrão na calibração |
| 116 | Benchmark público fresco com URL + data (SR vs independente) | `skills/manager/model-calibration §3` | mantida *(assistente)* | Sugestão adotada: permitido só com fonte citada (honestidade §5) |
| 117 | Detecção de modelo fora do catálogo / sem preço | `scripts/model-health.py (UNLISTED)` | mantida *(assistente)* | Sugestão adotada: tabela de preços local editável com data |
| 118 | Auditoria de tokens por agente + baseline de 1 turno | `scripts/token-audit.sh --probe; docs/ANALISE-tokens.md` | melhorada | §12 manager mede pacote, tokens, cache, buscas, compactações |
| 119 | Auditorias de modelos com catálogo/preços corporativos | `docs/AUDITORIA-MODELOS.md` | removida de propósito | §3 sem referências corporativas |

### Skills e roteamento

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 120 | Acervo de skills por papel + comuns (externo ao perfil, versionado no kit) | `skills/<papel>/**; skills/common/**` | mantida *(assistente)* | Skills por papel + comuns, distribuídas no pacote como dados, formato SKILL.md independente de runtime; o adaptador as instala/expõe no runtime (§20) |
| 121 | Protocolo comum carregado por todos (contrato de trabalho; vence em conflito) | `skills/common/dev-team-protocol` | melhorada | §12 camada fixa do pacote de contexto (perfil, honestidade, protocolo) |
| 122 | Roteador determinístico de skills por card (sem LLM) | `scripts/skills-router.py` | mantida *(assistente)* | Roteador determinístico por código escolhe as skills de cada task e as coloca no pacote de contexto (§20) |
| 123 | Carregar só a menor skill necessária | `souls/*.md §Contexto` | melhorada | §12 pacote enxuto por papel e referências em vez de conteúdo |
| 124 | Lint de skills (frontmatter, descrição ≤60) | `scripts/kit-lint.py` | mantida *(assistente)* | Lint de skills no CI (frontmatter, descrição curta) (§20) |
| 125 | Catálogo de origem com pin/licença/autor; skills ensure/install com quarentena, scan e bloqueio de licença | `catalog/skills-catalog.json; scripts/dtk/skills.py; scripts/skills-scan.py; openspec/changes/skills-install` | mantida *(assistente)* | Skills de terceiros só com pin de commit + licença compatível + scan; senão, quarentena (§20) |
| 126 | Vendorização de skills de terceiros (commit pinado) | `scripts/vendor-techleads.py; sources/techleads.json` | mantida *(assistente)* | Vendorização só com licença compatível com Apache-2.0 e atribuição (§20) |
| 127 | Cópia de skills locais incluindo acervo corporativo | `scripts/copy-local-skills.py; sources/local.json` | removida de propósito | §3 sem referências corporativas |
| 128 | Skills técnicas de arquitetura/domínio (DDD tático, acoplamento, decomposição modular, sizing) | `skills/arquiteto/*, skills/scout/domain-analysis, component-identification-sizing` | mantida *(assistente)* | Skills técnicas de arquitetura/domínio oferecidas como conhecimento opcional do architect/scout (§20) |
| 129 | Skills de diagrama (mermaid, draw.io) | `skills/scout/mermaid-diagrams, drawio-diagrams` | mantida *(assistente)* | Geração de diagramas (Mermaid no Markdown, .drawio) pelos exports do atlas (§8, §20) |
| 130 | Auto-melhoria: lição no card + patch na skill; lição local não viaja na branch do ciclo | `dev-team-protocol §Handoff; start-cycle §6` | mantida *(assistente)* | Sugestão adotada: lições gravadas no banco e propostas pelo manager com aprovação |
| 131 | Sessão de conselho: consulta rápida a 1 papel | `skills/common/advisor-session (Flash consult)` | melhorada | §6.1 @agente responde na thread, registrado, sem abrir card |
| 132 | Sessão de conselho: painel de 3–5 papéis em paralelo e stress-test adversarial | `skills/common/advisor-session (Painel/Stress-test)` | mantida *(assistente)* | Sugestão adotada: consulta a vários agentes na mesma mensagem, sem autorizar escopo |
| 133 | Oportunidades de aprendizado para o operador | `skills/common/learning-opportunities` | mantida | Implementada no escopo (AD-15, AC-19): ao fim do ciclo o manager registra `learning_opportunities` (o que foi bem, o que foi mal, o que mudar) e o relatório de ciclo apresenta a seção "Oportunidades de aprendizado" |
| 134 | Skill de Jira por CLI | `skills/produto/jira-cli` | removida de propósito | §2 non-goal integração embutida; §9.2 via MCP do usuário |
| 135 | Skills de projeto do repositório (.agents/skills) | `.agents/skills/README.md` | mantida *(assistente)* | Skills e instruções do próprio projeto que o runtime já carrega são respeitadas, nunca sobrescritas (§20) |

### Instalação, desinstalação e distribuição

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 136 | Wizard de instalação em 8 passos, idempotente, com backup | `dist/install.sh; GUIA-DE-USO §3` | melhorada | §2/§17 pip/uvx; §14 doctor |
| 137 | Suporte apenas macOS/Linux | `README §Pré-requisitos` | melhorada | §2/§3 Linux, Windows e macOS |
| 138 | Criação/atualização de perfis no runtime (SOUL, skills, toolsets) | `scripts/install-profiles.sh` | melhorada | §14 adaptadores por runtime |
| 139 | Diagnóstico check/status/drift com causa e próximo passo | `scripts/dtk/checks.py, cli.py; openspec/changes/console-instalador/specs/console-diagnostico` | melhorada | §14 doctor: Python, git, runtime, permissões, banco órfão, em linguagem simples (inglês) |
| 140 | Correção automática isolada (fix) com backup prévio | `scripts/dtk/cli.py (fix); spec console-correcao` | mantida *(assistente)* | Sugestão adotada: doctor --fix só para itens seguros, com confirmação |
| 141 | Backup/restore dos perfis instalados (retenção 2, guarda de caminho) | `scripts/dtk/backups.py; spec console-backup` | melhorada | §11.4 backup/restore do banco (3 mais recentes, integridade + SHA-256) |
| 142 | Preview + confirmação em ações destrutivas (default N; sem TTY exige --yes) | `scripts/dtk/cli.py; spec console-confirmacao` | melhorada | §11.2 uninstall mostra caminho/tamanho e confirma |
| 143 | Desinstalação por escopos com preview por padrão | `scripts/uninstall-kit.sh` | melhorada | §11.2 uninstall remove programa + banco, mantém backups |
| 144 | Contrato de CLI: exit codes 0/1/2/3, --json com schema_version, erro sem stack trace nem segredo | `scripts/dtk/cli.py, report.py` | mantida *(assistente)* | Sugestão adotada: fixar exit codes e saída JSON versionada para todos os comandos |
| 145 | Wrapper no PATH (dtk install) | `scripts/dtk/cli.py (install)` | melhorada | §17 entry point do pacote PyPI |
| 146 | Publicação só por tag, gate do export antes de upload, sha256/bytes/arquivos declarados, verificação pelo lado do consumidor | `dist/DIST-README.md; openspec/specs/dist-publicacao; ADR-dist-via-tag` | melhorada | §17 GitHub Actions + Releases + PyPI; SemVer automático |
| 147 | Pipeline de publicação em forja corporativa (CI + registry privado + token) | `ADR-dist-via-tag; tests/dist/*` | removida de propósito | §3/§17 sem forja corporativa; público no GitHub |
| 148 | VERSION espelha a tag; divergência falha | `ADR-dist-via-tag D-7` | melhorada | §17 SemVer automático por Conventional Commits + changelog |
| 149 | Gate de sanitização do pacote (resíduo pessoal/corporativo, literal de provider, artefato proibido) | `scripts/export-dist.sh (T1/T2/T3); openspec/specs/dist-sanitizacao` | mantida *(assistente)* | Sugestão adotada: verificação em CI de termos proibidos e caminhos absolutos |
| 150 | Dois canais (pacote sanitizado × clone completo) | `README §Instalação` | melhorada | §17 PyPI + repositório público |
| 151 | Sem dependências fora da stdlib | `README §Construído com; scripts/dtk/__init__.py` | mantida | §3 núcleo só stdlib |

### Runtime e adaptadores

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 152 | Hermes como runtime obrigatório (perfis, memória, kanban do motor) | `README §Construído com` | removida de propósito | §1/§14 independente de runtime; nada exclusivo do Hermes vira requisito |
| 153 | Patches no motor do Hermes (registry, applier, fix do gateway, restart) | `patches/**; scripts/apply-patch.sh, apply-gateway-fix.sh; scripts/dtk/patches.py` | removida de propósito | §14 nenhuma capacidade exclusiva do Hermes no núcleo |
| 154 | Contrato de runtime por níveis (G1–G9) com promoção só por prova executada | `docs/portabilidade/CONTRATO-RUNTIME.md; scripts/runtime-check.py; openspec/specs/runtime-contrato` | melhorada | §14 matriz de capacidades suportado/degradado/ausente no banco + CI |
| 155 | Registro de runtimes com perdas declaradas | `portability/runtimes.tsv` | melhorada | §14 matriz gravada no banco; board mostra o modo |
| 156 | Adaptador Claude Code: agentes gerados dos perfis, comando, regras, MCP stdio, hooks | `adapters/claude-code/**` | melhorada | §14 Claude Code após Hermes |
| 157 | Geração determinística dos agentes a partir dos perfis, com --check | `adapters/claude-code/gen-agents.py` | mantida *(assistente)* | Sugestão adotada: fonte única de perfis gerando artefatos por runtime, verificável em CI |
| 158 | Permissões escopadas por nome (sem wildcard/bypass) e aviso de workspace trust | `adapters/claude-code/README.md; install.sh` | mantida *(assistente)* | Sugestão adotada: adaptador declara permissões mínimas; doctor verifica |
| 159 | Merge de config do projeto com backup, idempotente | `adapters/claude-code/lib/merge_json.py` | mantida *(assistente)* | Sugestão adotada: instalação de adaptador nunca sobrescreve config do usuário sem backup |
| 160 | Codex e outros runtimes apenas mapeados (sem prova) | `portability/runtimes.tsv` | melhorada | §14/§16 Codex com CI de capacidades na v1.0 |
| 161 | Smoke de ida e volta do servidor MCP | `adapters/claude-code/smoke/*` | melhorada | §14 testes do roteiro de capacidades em CI |
| 162 | Fence de mutação/approvals do runtime e reexecução pelo operador quando o guardrail do worker bloqueia | `dev-team-protocol item 12` | mantida *(assistente)* | Sugestão adotada: registrar "bloqueado por política do runtime" como falha operacional, não de qualidade |

### Testes e qualidade do kit

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 163 | Suíte de testes stdlib (runner próprio, casos isolados em subprocesso) | `tests/run.py; tests/cases/*` | mantida *(assistente)* | Sugestão adotada: unittest stdlib em matriz de 3 SOs no GitHub Actions |
| 164 | Guarda de não-vazamento de fixture (snapshot do home real antes/depois) | `scripts/fixture-guard*` | mantida *(assistente)* | Testes nunca tocam o banco/pasta de dados reais: guarda compara o diretório de dados antes/depois (§20) |
| 165 | Testes de paridade wizard × console e de fallback | `tests/cases/test_wizard_*` | mantida *(assistente)* | Sugestão adotada: testes de paridade entre CLI e board (mesma decisão, mesmo efeito) |
| 166 | Verificação pós-merge (suíte + check + contagem de casos crescendo) | `dev-team-protocol (tríplice check)` | mantida *(assistente)* | Sugestão adotada: CI obrigatório em PR do próprio kit |
| 167 | Fragmentos de patch com verify/rollback por task | `patches/fragments/*` | removida de propósito | Ligado ao motor do Hermes (§14) |

### Painel e visualização

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 168 | Painel vivo local lendo o banco, polling, porta configurável | `docs/flow/serve-panel.py; scripts/panel-up.sh` | melhorada | §9.1 board stdlib em 127.0.0.1, polling, com token/Origin/Host e escape |
| 169 | Tema visual lúdico (RPG: heróis, monstros, diário) | `docs/flow/gen/**; docs/flow/rpg/**; serve-panel.py` | removida de propósito *(assistente)* | Tema RPG não é portado; referência visual é a prévia do board (§9.1) |
| 170 | Diagrama do fluxo de entrega (HTML) | `docs/flow/delivery-flow*.html` | mantida *(assistente)* | Sugestão adotada: diagrama do fluxo §6.2 na documentação pública |
| 171 | Atlas de fluxos como primeiro passo do recon | `souls/scout.md §Passo 0; skills/scout/atlas-fluxos` | melhorada | §5 dois atlas (regras de negócio e dependências técnicas) em paralelo à entrevista |
| 172 | Formato do atlas: HTML interativo self-contained + draw.io (raia por endpoint/worker, tabela de contrato) | `skills/scout/atlas-fluxos; docs/atlas-fluxos/*; pipeline/` | mantida *(assistente)* | Atlas exportado em Markdown + HTML estático + .drawio, todos gerados por stdlib a partir do banco (§8) |
| 173 | Reaproveitar atlas existente e reportar divergências contra o código | `skills/scout/atlas-fluxos §Ciclo` | mantida *(assistente)* | Sugestão adotada: atlas por projeto no banco, reaproveitado e atualizado por demanda |
| 174 | Painel multi-sessão/multi-board (proposta) | `docs/flow/PROPOSTA-multi-sessao.md` | mantida *(operador)* | Reversão por decisão do operador (msg 249): multi-sessão/multi-board com múltiplos operadores por instalação e boards ativos simultâneos, isolamento por sessão e painel de navegação `/sessions` (AD-04, AC-18) |

### Segurança

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 175 | Nunca imprimir segredos nem commitar credenciais | `dev-team-protocol §Segurança` | mantida *(assistente)* | Sugestão adotada: regra transversal explícita para os agentes |
| 176 | Ações irreversíveis (force-push, rm -rf, migrações destrutivas) exigem aprovação humana | `dev-team-protocol §Segurança` | mantida *(assistente)* | Sugestão adotada: lista de ações irreversíveis no repo do usuário que exigem aprovação |
| 177 | Política de severidade (≥alto com evidência bloqueia; médio/baixo viram card/aceite registrado) | `souls/seguranca.md` | mantida *(assistente)* | Sugestão adotada: definir "problema" por severidade |
| 178 | Triagem de varredura de segredos (redacted, falsos positivos, aceite do dono) | `dev-team-protocol/references/secret-scanning-triage.md` | mantida *(assistente)* | Sugestão adotada: parte da varredura do security-agent |
| 179 | Exclusão estrutural de segredos na leitura de config e redação de texto do operador antes de persistir | `scripts/dtk/kit.py; board/toque.py` | mantida *(assistente)* | Sugestão adotada: redação de padrões de segredo antes de gravar no diário/banco |
| 180 | Painel lido em modo somente leitura | `docs/flow/serve-panel.py` | melhorada | §9.1 token por sessão, Origin/Host, escape; ações limitadas a PRD/TRD |

### OpenSpec

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 181 | SDD com OpenSpec (change como fonte de verdade, validate --strict, tasks.md, archive) | `skills/*/openspec; skills/common/start-cycle §SDD; openspec/**` | melhorada *(operador)* | SDD mantido como método, agnóstico de ferramenta: specs (PRD/TRD/plano) no SQLite; export opcional para formatos como OpenSpec/spec-kit via adaptador (§8.1) |
| 182 | Specs do próprio kit mantidas em OpenSpec | `openspec/specs/*; openspec/changes/*` | melhorada *(assistente)* | Repositório nowuseeme especificado por SDD em docs/ (este conjunto de specs), sem depender de OpenSpec |

### Outros

| # | Capacidade | Onde no original | Status no Now U See Me | Onde no design / justificativa |
|---|---|---|---|---|
| 183 | Status periódico ao operador sem custo de tokens (cron lendo o banco) | `dev-team-protocol §Disciplina de contexto` | melhorada | §9.1 board com polling; §10 status na thread sob demanda |
| 184 | Delegação de leitura pesada com retorno comprimido + amostragem das citações | `dev-team-protocol §Delegação` | melhorada | §12 janelas por papel; §10 afirmações verificadas checam arquivo:linha |
| 185 | Higiene de saída (não despejar logs; evidência = linha decisiva) | `souls/dev.md, qa.md, scout.md` | melhorada | §12 referências em vez de conteúdo |
| 186 | Descrição de entrega com números, riscos e lacunas declarados | `dev-team-protocol §Critérios` | melhorada | §6.2 pronto para merge com commits, riscos, reversão |
| 187 | Fechar um item antes de abrir o próximo; dividir correções por escopo disjunto | `dev-team-protocol itens 7-8` | mantida *(assistente)* | Sugestão adotada: regra do manager ao paralelizar |
| 188 | Documentação histórica dos ciclos do próprio kit (PRD/plan/ADR/estado/limitações) | `docs/prd, docs/plan, docs/design, docs/context, docs/ESTADO.md, docs/RELATORIO-LIMITACOES-*.md` | melhorada | Implementada como histórico de ciclos do kit (AD-16, AC-20): snapshots de PRD, TRD, relatório e decisões em `cycle_snapshots`, marcação `demands.is_kit_cycle` e exportação para `docs/now-u-see-me/history/<demanda>/` |
| 189 | Guia de uso, quickstart, troubleshooting e FAQ | `GUIA-DE-USO.md; QUICKSTART.md; README.md` | mantida *(assistente)* | Sugestão adotada: README + quickstart + troubleshooting alinhados ao doctor |
| 190 | Atribuição, contribuidores e licenças de terceiros | `ATTRIBUTION.md; CONTRIBUTORS.md` | melhorada | §17 Apache-2.0, repositório público (detalhar ATTRIBUTION) |

## Melhorias do Now U See Me sem equivalente no original

| Melhoria | Design |
|---|---|
| Thread única com menções entre agentes e consulta direta `@agente` registrada sem abrir card | §6.1 |
| `data-agent` (9º agente) para modelagem, migração, ingestão e trade-offs de dados | §5 |
| TRD humano + TRD-agente com profundidade proporcional à complexidade | §5, §8 |
| Avaliação C/I/R por task: pior dimensão de risco define proteção mínima; "não avaliada" nunca vira "baixa"; sem média entre eixos | §7 |
| Trilhas enxuta/padrão/reforçada com piso por risco de dados/segurança e métrica de quantas enxutas subiram | §6.4, §10 |
| Ensaio de reversão na trilha reforçada | §6.4 |
| Retest da versão combinada quando a branch principal avança | §5 |
| Lista de impacto do scout orienta a regressão; tocar fora exige explicação | §7 |
| Atlas de dependências técnicas (apps, APIs, bancos, filas) além das regras de negócio, em paralelo à entrevista | §5 |
| Documentos versionados no SQLite, exportados para leitura, edição reimportada como nova versão e divergência avisada (sem escolher lado) | §8 |
| Board com segurança obrigatória (token por sessão, Origin/Host, escape) e decisão concorrente "primeira vence" | §9.1 |
| Espelho externo genérico via MCP do runtime, só de ida, sem credenciais no kit | §9.2 |
| Diário de redundância JSON com escrita atômica, idempotência, SHA-256 e quarentena | §11.3 |
| Backup do banco com `integrity_check` + SHA-256, retenção de 3 e `restore` com backup do estado atual | §11.4 |
| Exclusão de dados só por ordem do operador, executada por Python, com registro mínimo | §11.2 |
| `uninstall` que apaga o banco e mantém backups; detecção de banco órfão | §11.2, §14 |
| Aviso contra banco em pasta sincronizada | §3, §11.1 |
| Pacote de contexto em camadas (estável primeiro, para cache de prompt), janela nova por task e remontagem após compactação sem resumir decisões/critérios/gates | §12 |
| Sessão automática (modo A/B) disparada por decisão no board, com reserva de cota e trava por demanda | §13 |
| Afirmações verificadas por código (verificadas, contraditas, não verificáveis, sem evidência) | §10 |
| Análise do manager separada dos números; propostas com evidência, efeito esperado e custo de errar | §10 |
| Relatório de ciclo também para demanda cancelada; C/I/R previstos × reais; previsto pelo scout × diff real | §10 |
| Matriz de capacidades por adaptador gravada no banco (suportado/degradado/ausente) e CI do roteiro | §14 |
| `doctor` em linguagem simples | §14 |
| Multiplataforma (Windows incluso) e instalação via `pip`/`uvx` | §2, §17 |
| Projeto público Apache-2.0 com SemVer automático e changelog gerado | §17 |
| Fases, agentes, gates e entregas como dados/configuração (preparo para uso não técnico) | §15 |
| Fase 0 com custos medidos e critério de saída da v0.1 em 5 demandas reais | §16 |

## Resumo

| Status | Linhas |
|---|---|
| mantida | 94 |
| melhorada | 82 |
| removida de propósito | 14 |
| A DECIDIR | 0 |
| **Total** | **190** |

74 linhas que estavam A DECIDIR foram resolvidas em 2026-12-26: marcadas *(operador)* quando você decidiu e *(assistente)* quando é escolha do assistente, corrigível. Ver design §20.

Reversão de 2026-12-28 (msgs 242, 249 e 253; PRD v7): as linhas #36 (`plan_review` gate, AC-14/AD-06), #73 (CLI de operador, AC-15/AD-07), #133 (oportunidades de aprendizado, AD-15/AC-19), #174 (multi-board/multi-sessão, AC-18/AD-04) e #188 (histórico de ciclos do kit, AC-20/AD-16) deixaram de ser "removida de propósito" e passaram ao status implementado indicado na matriz. O total fora de escopo passa de 19 para 14 itens: #28, #37, #55, #60, #76, #109, #119, #127, #134, #147, #152, #153, #167, #169. Alinhado à reavaliação do scout (msg 394).
