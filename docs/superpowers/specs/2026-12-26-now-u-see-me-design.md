# Now U See Me — Design

> Status: rascunho para aprovação do operador · 2026-12-26
> Licença do projeto: Apache-2.0 · Hospedagem: GitHub (público)
> Origem: reconstrução pública do `ai-dev-team-v1.0.0` (referência local, não é dependência).
> Convenção deste documento: **[decidido]** = decisão do operador; **[proposta]** = escolha do assistente, corrigível; **[builder]** = deixado para quem implementa.

---

## 1. Intenção

Um kit público de **9 agentes de IA** que conduz uma demanda de software da entrevista até **"pronto para merge"**, numa **única thread**, aberta com um **único comando** (`/now-u-see-me`). O operador conduz em linguagem natural: inicia a demanda, acompanha os repasses entre agentes, revisa e aprova PRD e TRD, e consulta qualquer especialista diretamente — sem operar board nem decorar comandos.

**Por quê:** o `ai-dev-team` funcionava, mas era preso a um runtime (Hermes), tinha referências corporativas e exigia operar um board. O Now U See Me mantém o que funcionava (gates humanos, números calculados por código, honestidade) e o torna público, multiplataforma e independente de runtime.

**Promessa [decidido]:** *conduzir* não exige programar. *Instalar*, na v1.0, ainda pode exigir alguém técnico; o comando `doctor` reduz essa barreira.

## 2. Goals, non-goals, anti-goals

**Goals**
- Instalação por qualquer pessoa técnica em Linux, Windows e macOS (`pip`/`uvx now-u-see-me`).
- Uma entrada (`/now-u-see-me`) e uma thread para tudo.
- Critérios de aceite rastreados do PRD-agente e do TRD-agente até a verificação do QA, com evidência.
- Agentes honestos: não inventam, não cedem quando o operador erra, buscam ou perguntam diante de lacunas.
- SQLite como fonte única de verdade; números de relatório calculados por código.
- Release automatizado: GitHub Actions + Releases + PyPI, Conventional Commits, SemVer.
- **v1.0 superior ao `ai-dev-team`**, definido como: matriz de paridade completa (nenhuma capacidade perdida sem decisão registrada) + as melhorias listadas nela. Ver `2026-12-26-now-u-see-me-parity-matrix.md`.

**Non-goals**
- Deploy e infraestrutura (o fluxo termina em "pronto para merge"; o merge é ação do operador).
- Substituir code review humano.
- Framework opinativo de aplicação.
- Integração embutida com Jira, GitLab ou ferramentas corporativas (espelho externo é opcional e via MCP do runtime do usuário — §9).
- Uso não técnico (planejar eventos, textos etc.) — **ideia futura** (§15), mas o núcleo não deve fechar essa porta.
- Comparação medida de custo/qualidade contra o `ai-dev-team` — não será feita; "superior" = matriz de paridade.

**Anti-goals** (falha mesmo funcionando)
- Agente que concorda quando o operador está errado.
- Agente que preenche lacuna com suposição.
- Escopo crescendo sem aprovação.
- Métrica de fachada: número estimado por modelo, zero onde deveria haver `—`, nome de métrica que promete mais do que mede.
- Ação de interface que contorna gate humano, QA ou segurança.

## 3. Restrições

- **Linguagem:** Python. **Núcleo só com a biblioteca padrão** (sem dependências de runtime) [decidido].
- **Plataformas:** Linux, Windows, macOS.
- **Runtimes:** Hermes (primeiro, fase 0), depois Claude Code e Codex, por adaptadores.
- **Sem referências corporativas** do kit original (empresas, plataformas internas, GitLab) em código, docs, exemplos ou histórico. O CI verifica com uma lista de termos proibidos mantida fora do repositório público *[assistente]*.
- **Sem credenciais de terceiros** guardadas pelo Now U See Me.
- O banco **não** deve ficar em pasta sincronizada (OneDrive/Dropbox corrompem SQLite em uso).
- **Idioma [decidido]: o kit é só em inglês** — perfis dos agentes, templates, avisos, mensagens da CLI, documentação pública e documentos exportados. *[assistente]* Os agentes conversam com o operador no idioma em que ele escreve; os artefatos gravados e exportados ficam em inglês. Este documento de design fica em pt-BR enquanto é discutido e será traduzido antes de o repositório ser publicado.

## 4. Abordagens consideradas

| Abordagem | Trade-off | Escolha |
|---|---|---|
| **Núcleo novo em Python dentro de `nowuseeme`**, adaptadores por runtime | Um repositório público, sem herdar nomes/decisões antigas; board e estado escritos do zero | **Escolhida [decidido]** |
| Recuperar `fluxo-agentico` como dependência | Reaproveita trabalho, mas o código-fonte não existe mais localmente (`C:\Projetos\fluxo-agentico_nucleo` sumiu) e foi feito para outro fluxo | Descartada |
| Portar o kit original | Preso ao Hermes e ao board dele | Descartada |

Board:

| Abordagem | Trade-off | Escolha |
|---|---|---|
| **Kanban próprio local lendo o SQLite** | Um banco só, mostra nossos gates; custo de construir | **Escolhida [decidido]** |
| Kanboard/Vikunja alimentados pelo banco | Dois bancos + sincronização, PHP/Docker | Descartada |
| GitHub Projects | Dados fora do SQLite, depende de rede | Descartada (pode ser espelho, §9) |

## 5. Agentes [decidido]

| Agente | Papel |
|---|---|
| `product-agent` | Entrevista o operador; pesquisa (web, ecossistema livre); estratégia, impacto, requisitos funcionais e não funcionais, critérios de aceite, métricas. PRD humano + PRD-agente (inclui mapa de oportunidades, fraquezas e escopo). Valida a entrega contra o PRD. |
| `scout-agent` | Somente leitura, evidência `arquivo:linha` + SHA. Em projeto existente, trabalha **em paralelo à entrevista** e gera dois atlas: regras de negócio (linguagem fluida) e dependências técnicas (apps, componentes, APIs, bancos, serviços, filas). Após o PRD aprovado, avalia **a demanda específica** (complexidade, impacto, risco, caminhos, lacunas). |
| `architect-agent` | TRD (Technical Reference Document, substitui o ADR): interfaces, contratos, trade-offs com racional. Profundidade do TRD proporcional à complexidade. Revisa o plano antes do dev. Valida a entrega contra o TRD. Invoca o `data-agent` quando há dados. |
| `planner-agent` | Plano `épico > task > subtask`, derivado do PRD + TRD aprovados. |
| `developer-agent` | Executa o plano; **não arbitra**. Contradição técnica ou desvio → para o trecho e menciona `manager-agent` **e** `architect-agent`; se afetar escopo, também `product-agent`. |
| `security-agent` | Threat model em par (humano + agente). Varre ao fim de **cada** entrega do dev. Problema → volta ao dev; melhoria → reportada. |
| `qa-agent` | Verifica os critérios do PRD-agente **e** do TRD-agente no **commit declarado**, com evidência. Bug → dev corrige → QA retesta. Melhoria → reportada. Se a branch principal avançar antes da integração, retesta a versão combinada. |
| `manager-agent` | Valida entrada/saída de fases, paraleliza dev e QA em tasks independentes, mede (com números do banco), relatório de ciclo, modelo por papel, redução de tokens, afirmações verificadas; aciona o operador. **Único que pede exclusão de dados**, só sob ordem do operador (quem executa é Python). |
| `data-agent` | Especialista sob demanda: modelagem, consultas, ingestão/processamento, armazenamento, migração, trade-offs. Convocado pelo arquiteto (e por outros agentes quando necessário). |

**Honestidade transversal:** nenhum agente inventa; afirmações factuais vão com evidência; lacuna → buscar no banco ou perguntar.

## 6. Fluxo

### 6.1 Thread e roteamento [decidido]
- `/now-u-see-me <pedido em linguagem natural>` abre a demanda e chama o `product-agent`.
- Projeto existente é sinalizado em linguagem natural (sem detectar `.git`, sem formulário); nesse caso o `scout-agent` entra em paralelo.
- Cada agente fala por si e **menciona o próximo** ao repassar. Não há apresentador central.
- **Consulta direta:** `@nome-do-agente <pergunta>` responde na thread, fica registrada como consulta, **não** abre card e **não** autoriza mudar escopo ou plano.

### 6.2 Ciclo formal (trilha padrão)
```
/now-u-see-me
 → product-agent: entrevista  (+ scout-agent em paralelo se há código: 2 atlas)
 → PRD humano + PRD-agente            ── GATE HUMANO 1: aprovar PRD
 → scout-agent: avaliação da demanda (C/I/R, caminhos, lacunas)
 → architect-agent (+ data-agent): TRD humano + TRD-agente
   security-agent: threat model (par)  ── GATE HUMANO 2: aprovar TRD
 → planner-agent: plano épico > task > subtask
 → architect-agent: revisão do plano (técnica, não é gate humano)
 → por task:  developer-agent → security-agent (varredura) → qa-agent (commit declarado)
              bug → dev → retest   ·   melhoria → reportada
 → architect-agent valida contra TRD → product-agent valida contra PRD
 → "pronto para merge" + relatório de ciclo
```
- O operador pode intervir a qualquer momento.
- **Fim [decidido]:** "pronto para merge" com: o que foi testado (commits), riscos restantes, como reverter. Não há aceite final adicional; o merge é ação do operador fora do kit.

### 6.3 Destino dos problemas [decidido]
| Situação | Destino |
|---|---|
| Bug contra critério aprovado | Volta ao dev; QA retesta |
| Melhoria | Reportada como sugestão |
| Premissa quebrada / contradição técnica | Dev para o trecho; `manager-agent` + `architect-agent`; `product-agent` se afetar o PRD. Operador recebe: o que mudou, evidência, o que decidir |
| Achado de segurança | Problema → dev; melhoria → reportada |

### 6.4 Trilhas proporcionais [decidido]
| Trilha | Quando | O que muda |
|---|---|---|
| Enxuta | C/I/R baixos | 1 resumo (PRD resumido + plano), **uma** aprovação humana, agentes: produto, dev, segurança, QA |
| Padrão | Caso geral | Fluxo completo (§6.2) |
| Reforçada | Risco alto | + threat model completo + ensaio de reversão |

- Risco de **dados** ou **segurança** (dados pessoais, autenticação, permissões, migração) força **no mínimo** a trilha padrão.
- O manager pode propor subir de trilha no meio; o operador aprova.
- Relatório mostra quantas demandas enxutas precisaram subir.
- Regras exatas de classificação por trilha: **[builder]**, respeitando as duas regras acima.

### 6.5 Git e "pronto para merge" [decidido]

- **Uma branch por demanda** (`nusm/<demanda>` *[assistente: prefixo]*), criada pelo núcleo a partir da principal.
- **Cada task numa branch e worktree próprias**, geridas pelo núcleo, para dev e QA trabalharem em paralelo sem colisão.
- Agentes fazem commit **só nas branches da demanda**; **nunca na principal e nunca dão push**. O núcleo bloqueia essas operações.
- Ao fechar, as tasks são integradas na branch da demanda e o QA **retesta o resultado combinado**. Se a principal avançou, retesta sobre ela.
- **"Pronto para merge" = branch local da demanda integrada e retestada.** Push, PR e merge são do operador.
- *[assistente]* Uma demanda atua em **um repositório** na v1.0; demandas multi-repositório ficam como ideia futura. O atlas pode citar outros repositórios como dependências, sem alterá-los.
- *[assistente]* Ações irreversíveis no repositório do usuário (force-push, `rm -rf` fora do worktree, migração destrutiva, reescrita de histórico) exigem aprovação do operador na thread.

## 7. Avaliação: complexidade, impacto, risco [decidido]

Cada eixo muda uma decisão:
- **Complexidade** (quantos caminhos o fluxo de negócio abre) → profundidade do TRD.
- **Impacto** (quanto a mudança mexe no produto: telas, módulos, APIs, tabelas, serviços) → lista do scout que orienta a regressão do QA; tocar fora da lista exige explicação antes do aceite.
- **Risco** (comportamento, contratos, dados, segurança, desempenho) → **a pior dimensão** define a proteção mínima: médio → plano de reversão; alto → também proteção específica com evidência. Sem dado para uma dimensão → **"não avaliada"**, nunca "baixa". Nada de média entre eixos.

Hierarquia: **épico** agrega; **task** tem C/I/R com justificativa; **subtask não tem nota própria**. Subtask fecha por critério verificado pelo QA; task fecha pelas subtasks; épico pelas tasks.

## 8. Documentos [decidido]

- Oito por demanda (trilha padrão): PRD humano/agente, TRD humano/agente, threat model humano/agente, atlas de regras de negócio, atlas de dependências técnicas.
- **Conteúdo versionado no SQLite** (fonte de verdade).
- **Exportados como arquivos no projeto**, para leitura: `docs/now-u-see-me/<demanda>/prd.md`, `trd.md`, `threat-model.md`, `atlas-*.md` [proposta de caminho].
- Edição do operador num arquivo exportado → reimportada como **nova versão** no banco. Se arquivo e banco divergirem, o time avisa o operador em vez de escolher um lado.
- Correções nos documentos humanos propagam para os espelhos-agente.
- Formato concreto dos arquivos e mecanismo de detecção de edição: **[builder]**.

### 8.1 SDD, agnóstico de ferramenta [decidido]
- O Now U See Me segue **desenvolvimento guiado por especificação (SDD)**: PRD, TRD e plano são as especificações; o código segue o que foi aprovado, e os critérios são verificados contra elas.
- **Agnóstico ao OpenSpec** (e a qualquer ferramenta de SDD): as specs vivem no SQLite, num modelo próprio — requisitos com ID e cenários de aceite (dado/quando/então) *[assistente: formato]*.
- *[assistente]* Exportadores opcionais podem escrever as specs no formato de uma ferramenta (OpenSpec, spec-kit) quando o projeto já a usa. São adaptadores de saída, nunca fonte de verdade, e nenhum é necessário para o fluxo funcionar.

## 9. Board e espelho externo

### 9.1 Board local [decidido]
- Kanban próprio servido localmente por Python stdlib (`127.0.0.1`), lido do SQLite, aberto ao pedir na thread ("abre o board").
- Colunas por fase; cards = tasks, com responsável, C/I/R, critérios, evidências, histórico. Faixa "aguardando você" no topo.
- **Ações no board: apenas aprovar ou recusar PRD e TRD.** Equivalem à aprovação na thread; ficam gravadas no banco e aparecem na thread.
- **No chat:** responder a bloqueios, mudar prioridade, comentar. Bloqueios aparecem no board com "responda no chat".
- **Cards mudam de fase só pelo fluxo** (dev → segurança → QA → validação). Sem arrastar.
- Atualização por polling [proposta: stdlib não tem WebSocket].
- Decisões concorrentes (board e chat ao mesmo tempo): o banco aceita a primeira; a segunda recebe "já decidido".
- **Segurança obrigatória:** token por sessão do board, verificação de `Origin` e `Host`, todo texto do banco escapado no HTML.
- Limites: só a máquina local; um operador por instalação; para mostrar a alguém, usar a página estática (§10).
- Prévia aprovada em conversa (dados fictícios): referência visual, não especificação de pixels.

### 9.2 Espelho externo via MCP [decidido]
- O usuário configura o MCP do provedor (Jira, Linear, GitHub Projects, Trello…) **no próprio runtime**; credenciais ficam lá.
- Pedido na thread ("@manager-agent espelha no Jira, projeto X"); o manager sincroniza **a cada transição registrada**, agrupando.
- **Só de ida** (banco → externo). Banco guarda o mapeamento card local ↔ externo e a última sincronização.
- O espelho **não decide**: "Done" no externo não aprova nada; divergência → aviso na thread e regravação do estado verdadeiro.
- Excluir no externo não exclui no banco. Comentários externos entram como informação marcada com a origem.
- Espelho **resumido por padrão** (título, fase, responsável, notas, link); conteúdo completo só se o operador pedir.
- Ida e volta limitada: ideia futura (§15).

## 10. Relatórios [decidido]

Três visões do mesmo banco:
1. **Na thread, sob demanda** ("@manager-agent como está o projeto?").
2. **Página local** HTML estática gerada do banco, sem servidor e sem JS de terceiros, caminhos pessoais ocultados.
3. **Relatório de ciclo**, publicado na thread e gravado no banco, ao fim de cada demanda (**ciclo = uma demanda do início a "pronto para merge" ou cancelamento**; cancelada também gera relatório). Sem relatório periódico.

Princípios (herdados do `ai-dev-team`): números 100% do banco, por código; `—` sem dado + o que falta medir; agregados somam brutos (nunca média de médias); falha operacional separada de falha de qualidade; espera humana sem auto-desbloqueios; glossário com fórmula; seção de metodologia e limitações; métrica só entra se mede algo melhorável e o nome não mente.

Seções: leitura da demanda · desempenho p50/p80/p90/p95 por fase e agente · repositórios/partes tocadas (previsto pelo scout × diff real) · entrega (DORA adaptado: produção marcada "fora do alcance do kit", não zero) · fluxo (dependência, fila, execução, espera humana) · tendência (só na página local, entre demandas) · confiabilidade e custo (custo estimado marcado como tal) · C/I/R previstos × reais com justificativa · autonomia (intervenções, tempo de resposta) · cobertura SPACE · **afirmações verificadas** por agente · calibração de modelos · **análise do manager** (seção à parte, cita os números) · propostas do manager (evidência, efeito esperado, custo de errar; nada aplicado sem aprovação) · glossário · metodologia.

**Afirmações verificadas [decidido o nome]:** agentes registram afirmações factuais em formato estruturado (afirmação, evidência, tipo). Python confere o verificável mecanicamente (arquivo:linha existe, commit existe, teste passou, critério consta no PRD/TRD). Relatório mostra: verificadas, contraditas, não verificáveis por código, sem evidência. Contradições de revisão cruzada entram com evidência do revisor. Limite declarado: o que não foi declarado não é medido. Formato do registro: **[builder]**.

## 11. Dados e persistência

### 11.1 SQLite central [decidido]
- **Um banco por instalação**, todos os projetos dentro, separados por identificador de projeto.
- Local: pasta de dados do usuário, fora do pacote: `~/.nowuseeme/nowuseeme.db` (Linux/macOS), `%LOCALAPPDATA%\nowuseeme\nowuseeme.db` (Windows); caminho configurável (com aviso contra pastas sincronizadas).
- Guarda **tudo**: mensagens e menções da thread, consultas diretas, intervenções, decisões (com autor, horário, motivo), épicos/tasks/subtasks/transições/critérios, evidências, execuções (agente, modelo, tokens, tempo, retrabalho), afirmações, relatórios, versões dos documentos, matriz de capacidades dos adaptadores, mapeamento do espelho.
- Atualizações de versão migram o esquema com backup antes; falha → banco anterior intacto.
- **Evidências grandes [decidido]: também no SQLite**, comprimidas (zlib, stdlib) e com limite de tamanho. *[assistente]* Limite padrão de 5 MB por evidência depois de comprimida, configurável. Acima disso, guarda-se início e fim do conteúdo, o tamanho e o SHA-256 do original, e a evidência fica marcada como **truncada** — o relatório e o QA nunca a tratam como completa.
- *[assistente]* Antes de gravar no diário ou no banco, padrões conhecidos de segredo (tokens, chaves, senhas em URLs) são mascarados por código.

### 11.2 Exclusão [decidido]
- Agentes **não** apagam. Só o `manager-agent` pede exclusão, **só sob ordem do operador**; quem executa é Python (o núcleo bloqueia qualquer outro caminho).
- Cada limpeza deixa registro mínimo (quando, por ordem de quem, abrangência, quantidade), sem o conteúdo; o operador pode mandar apagar o registro também.
- Atualizar versão nunca apaga.
- **Desinstalar apaga o banco**: `now-u-see-me uninstall` (mostra caminho/tamanho, confirma, remove programa + banco) e instaladores nativos (quando existirem). `pip uninstall` direto não executa código: documentado; reinstalação e `doctor` detectam banco órfão e perguntam.

### 11.3 Diário de redundância [decidido: só Python, sem LLM]
- Toda gravação passa primeiro por JSON em `journal/<demanda>/` ao lado do banco, depois migra para o SQLite.
- Escrita atômica: `.tmp` → fsync → `os.replace`.
- Entrada: ID único, chave de idempotência, demanda, task, agente, tipo (mensagem, repasse, evidência, decisão, checkpoint), conteúdo, horário, SHA-256.
- Migração em transação, idempotente; JSON removido após confirmação (é passagem de dado, não exclusão).
- Recuperação ao abrir qualquer sessão, comando ou o board: reaplica pendências em ordem; hash inválido → `journal/quarentena/` + aviso por template na thread. Quarentena só é limpa sob ordem do operador.
- Decisões do operador também passam pelo diário; board mostra "gravando" até chegar ao banco.
- **Checkpoints capturados pelo adaptador** a partir dos eventos do runtime (mensagens, chamadas de ferramenta, arquivos alterados, comandos). Sem ganchos → `now-u-see-me checkpoint` chamado pelo agente, e o board marca "checkpoint manual".
- Limites: mesmo disco que o banco; perde-se o que não chegou a ser capturado.

### 11.4 Backup [decidido: só Python]
- API de backup do `sqlite3`, ao fim de cada ciclo, antes de migrações/atualizações e sob pedido.
- `PRAGMA integrity_check` + SHA-256 antes de aceitar a cópia; falha → descartada e anunciada.
- Destino escolhido na primeira execução; padrão `backups/` na pasta de dados com aviso "mesmo disco".
- **Mantém sempre as 3 mais recentes**; a mais antiga é removida ao entrar uma nova, com registro (ordem permanente do operador).
- `now-u-see-me restore` lista (data, ciclo, hash) e faz backup do estado atual antes de restaurar.
- **Desinstalar não apaga os backups**; reinstalação os detecta e oferece restaurar ou começar do zero.
- Sem criptografia (stdlib não tem criptografia forte): risco declarado para destino sincronizado; criptografia é ideia futura.

## 12. Contexto e janelas [decidido]

- **A memória do projeto é o banco, não a conversa.** A thread completa existe para o operador; cada agente vê uma fatia.
- **Janela nova a cada task** onde o runtime permitir (inclui entrevista, atlas, TRD, varreduras e consultas diretas).
- **Pacote de contexto** montado pelo núcleo por chamada, em camadas, estável primeiro (cache de prompt): fixa (perfil, honestidade, protocolo) → projeto (resumo PRD/TRD-agente com IDs de seção) → tarefa (card, critérios, contratos) → recente (decisões e mensagens que mencionam o agente).
- **Referências em vez de conteúdo** (`arquivo:linha`, SHA, IDs); conteúdo completo via `now-u-see-me context` / ferramenta MCP equivalente.
- **Janelas por papel** (scout lê muito e entrega atlas; dev: subtask + contratos + arquivos-alvo; segurança: diff + threat model; QA: critérios + commit; manager: números do banco).
- **Toda task termina com repasse gravado** (feito, evidências, decisões, perguntas abertas, o que o próximo precisa saber); o manager cobra repasse incompleto.
- Compactação do runtime não é desligável: depois dela, o agente remonta contexto do banco. Se o núcleo resumir algo, decisões, critérios, gates, bloqueios e evidências **nunca** são resumidos; o resumo é conferido contra o banco.
- Runtime sem janelas isoladas: agentes dividem a janela, pacote enxuto continua valendo.
- Manager mede: tamanho do pacote, tokens por agente, cache, buscas extras, compactações.

## 13. Sessão automática [decidido]

- **Modo A (sempre):** decisão sem sessão ativa fica gravada; board mostra "aguardando a sessão retomar"; o primeiro agente a voltar lê e anuncia.
- **Modo B (ligado por padrão):** aprovação ou recusa de PRD/TRD **feita no board** abre uma sessão sem tela do runtime (comando exato por adaptador — **[builder]**, verificado na fase 0).
- Aviso na primeira vez (o que acontece, custo médio medido); depois não reaparece. Desligável pela thread ou configuração.
- Só sobe se o adaptador suportar; senão volta para A e avisa o motivo.
- Uma sessão por demanda (trava no SQLite); se já houver uma aberta, ela recebe a decisão.
- Para no próximo ponto humano (gate, bloqueio, "pronto para merge").
- **Teto = limites do runtime**, com **reserva**: para ao usar metade da cota restante no início da sessão (proporção configurável). Runtime que não informa cota → para no próximo ponto humano ou quando o runtime cortar; board mostra "limite do runtime desconhecido". Corte do runtime → motivo registrado, demanda retoma do mesmo ponto.
- Sessão registrada como "iniciada pelo board após decisão X"; custo separado no relatório.
- Limite: a sessão sem tela não aparece no chat do runtime; o agente resume ao reabrir.

## 14. Runtimes e adaptadores

### 14.1 Quem orquestra [decidido]
- **O LLM do runtime orquestra.** Cada agente é um perfil (prompt + skills) carregado no runtime; o agente decide quando falar e menciona o próximo.
- **O núcleo Python é uma CLI + um servidor MCP, só com stdlib**, que:
  - guarda todo o estado no SQLite (mensagens da thread, decisões, cards, evidências);
  - monta os pacotes de contexto (§12);
  - **impõe as regras por código**: gates, ordem das fases, quem pode fazer o quê, bloqueio de exclusão, de push e de commit na principal. Uma chamada que viola uma regra é recusada com o motivo, independentemente do que o modelo tentar;
  - roda as rotinas determinísticas (diário, backup, relatórios, board).
- O adaptador liga as duas partes: instala os perfis/skills no runtime, registra o servidor MCP, captura eventos (checkpoints) e abre sessões sem tela (§13).
- O servidor MCP entra na **v0.1** *[assistente]*, porque é por ele que a thread e as regras chegam ao banco.
- *[assistente]* Os perfis são escritos uma vez (fonte única) e o adaptador gera os artefatos de cada runtime, com verificação em CI de que os gerados estão em dia.

### 14.2 Capacidades
- Cada adaptador declara uma **matriz de capacidades** gravada no banco: janelas isoladas/subagentes, ganchos de evento, execução sem tela, leitura de cota/limites, menções na thread. Estados: suportado / degradado / ausente. O núcleo **só usa o declarado**; o board mostra o modo da sessão.
- **Hermes primeiro** (fase 0). Claude Code e Codex depois. Nenhuma capacidade exclusiva do Hermes pode virar requisito do núcleo.
- Testes do roteiro de capacidades *[assistente]*: no CI do GitHub Actions, contra **simulações** de cada runtime (detectam quebra de contrato, sem chaves de API nem custo); contra os **runtimes reais**, rodados manualmente pelo operador antes de cada release, com o resultado gravado no banco e anexado ao release.
- *[assistente]* **Modelo por papel:** o kit define o modelo (e o esforço de raciocínio) de cada agente **onde o adaptador declarar essa capacidade**; onde não houver, só registra o modelo usado, e as seções de calibração do relatório viram observação, marcadas assim.
- `now-u-see-me doctor`: confere Python, git, runtime, permissões, banco órfão; explica em linguagem simples (em inglês, §3). `doctor --fix` só corrige itens seguros, com confirmação e backup.
- *[assistente]* Contrato da CLI: códigos de saída fixos (0 ok, 1 falha, 2 uso incorreto, 3 recusado por regra), `--json` com `schema_version`, erros sem stack trace nem segredo.

## 15. Ideias futuras (fora da v1.0)

- **Uso não técnico** (fluxo genérico: entrevista → pesquisa → plano → execução → revisão contra critérios). Preparação já na v1.0: fases, agentes, gates e entregas definidos como **dados/configuração**, não fixos no código.
- **Espelho de ida e volta limitado:** só prioridade e prazo voltam, como **proposta** gravada (origem, autor, horário), anunciada pelo manager e aplicada só sem conflito; conflito → as duas versões ao operador. Por demanda, desligado por padrão. Pré-requisitos: última sincronização por card (já existe no modo de ida), detecção de mudança externa, testes com ≥ 2 provedores. Sinal para priorizar: usuários que repriorizam pelo Jira com frequência.
- **Criptografia de backup** (exige dependência externa ou decisão de exceção à regra stdlib).
- Instaladores nativos (Windows, Homebrew, pacotes Linux) com Python embutido.
- Validação com outros usuários além do operador.
- Demandas que alteram mais de um repositório.

## 16. Roadmap

| Fase | Conteúdo | Critério de saída |
|---|---|---|
| **0 — teste descartável (Hermes)** | Roteiro fixo: janelas isoladas, menções na thread, ganchos, execução sem tela, leitura de cota; custo real de uma demanda pequena e de uma média | Matriz de capacidades do Hermes preenchida com evidência; custos medidos. *[assistente]* Se faltar janela isolada **e** gancho de eventos, o roteiro roda também no Claude Code e a v0.1 começa pelo runtime que passar; se faltar só uma das duas, a v0.1 segue no Hermes em modo degradado, declarado |
| **v0.1** | Núcleo (CLI + MCP), SQLite, diário, adaptador do primeiro runtime; fluxo produto → arquiteto → planner → dev → **segurança mínima** → QA; gates PRD/TRD no chat; trilha enxuta; relatório de ciclo; `uninstall`, `doctor`. *[assistente]* Segurança mínima = varredura de segredos + política de severidade (§20). **[decidido]** Sem scout na v0.1, a trilha é definida assim: (1) o `product-agent` propõe a trilha a partir da entrevista, que pergunta explicitamente sobre dados pessoais, autenticação, permissões e migração; (2) antes de a trilha ser fixada, o `security-agent` lê, só para leitura, as partes do código que a demanda vai tocar, procurando autenticação, permissões, dados pessoais, migração e segredos; achado de risco de dados ou segurança sobe a trilha para no mínimo padrão, com evidência `arquivo:linha`; (3) o operador confirma. Na v0.x, essa leitura passa para o `scout-agent` e o `security-agent` revisa a avaliação de risco dele. | **5 demandas reais** (trabalhos de verdade em projetos do operador, não exemplos de teste) chegam a "pronto para merge" sem edição manual do banco ou dos arquivos; zero perda de estado em quedas simuladas; intervenções e custo médio medidos |
| v0.x | Segurança, scout + atlas, threat model, trilha reforçada, board (acompanhar → aprovações), sessão automática, backup, página local, espelho MCP, Claude Code, Codex, data-agent completo | Critério por versão, definido no plano |
| **v1.0** | **Tudo o que este documento especifica** | Matriz de paridade completa (`2026-12-26-now-u-see-me-parity-matrix.md`, 190 capacidades) + `doctor` verde e roteiro de capacidades aprovado nos 3 runtimes (CI com simulações + execução real manual antes do release) |

Regra: nada novo entra numa versão em andamento; vai para ideias futuras.

## 17. Distribuição e release [decidido]

- PyPI (`pip install now-u-see-me`, `uvx now-u-see-me`), GitHub Releases, GitHub Actions.
- Conventional Commits; SemVer automático (`feat:` minor, `fix:` patch, `BREAKING CHANGE` major); changelog gerado.
- Licença Apache-2.0.

## 18. Deixado para o builder

- Esquema concreto do SQLite e migrações.
- Formato dos arquivos exportados e detecção de edição.
- Formato estruturado das afirmações e dos repasses.
- Regras de classificação das trilhas (respeitando §6.4).
- Comandos headless e captura de eventos por runtime (após fase 0).
- Intervalo de polling do board, porta, formato do token.
- Layout final do board (a prévia é referência).

## 19. Riscos residuais (declarados)

- Runtimes mudam sem aviso; CI detecta, não evita.
- v0.1 parecerá pobre perto do desenho completo.
- Classificação errada de trilha (mitigada por regras de piso de risco).
- Instalação do runtime de agentes está fora do nosso controle.
- "Afirmações verificadas" não mede o que não foi declarado.
- Estimativas de custo envelhecem com preços dos provedores.
- `pip uninstall` deixa o banco para trás.
- 5 demandas do próprio operador não provam uso por outras pessoas.

## 20. Escolhas do assistente vindas da matriz de paridade (corrigíveis)

A matriz de paridade encontrou capacidades do `ai-dev-team` que este design não cobria. Para nenhuma se perder sem decisão, ficaram assim:

- **Skills:** cada papel tem skills (comuns e próprias), distribuídas no pacote como dados, em formato SKILL.md independente de runtime. O adaptador as instala no runtime. Um roteador **por código** escolhe as skills de cada task e as põe no pacote de contexto. Lint de skills no CI. Skills de terceiros só com commit fixado, licença compatível com Apache-2.0 e varredura; senão, quarentena. Skills e instruções do próprio projeto que o runtime já carrega são respeitadas.
- **Lições aprendidas:** gravadas no banco; o manager propõe virar ajuste de skill ou perfil, e só aplica com aprovação do operador. A saúde das skills (uso, lições, fusão/aposentadoria) entra no relatório.
- **Destravar e diagnosticar:** task parada há tempo demais aparece no board e no `doctor` com a causa provável (diagnóstico só leitura). Destravar é pedido na thread, auditado no banco e com limite.
- **Retentativas:** limite por task (padrão 2 falhas iguais → bloqueia e pergunta ao operador), cooldown depois de limite de requisições, sem laço infinito.
- **Paralelismo:** limite configurável de tasks em paralelo por demanda; fechar um item antes de abrir outro que dependa dele; correções divididas por escopo sem sobreposição.
- **Aprovar com ressalva:** a aprovação de PRD/TRD aceita uma condição, gravada no banco e injetada no pacote de contexto das tasks seguintes.
- **Antes do gate do TRD:** o `qa-agent` assina a estratégia de verificação no TRD-agente e o `manager-agent` anexa a estimativa de capacidade e paralelismo. O arquiteto reverifica as premissas do scout se o código mudou desde a análise (SHA). Na trilha reforçada, o TRD inclui um pré-mortem.
- **Validação estrutural por código** do PRD e do TRD antes de cada gate (critérios com ID, decisões pendentes respondíveis, tamanho máximo).
- **Segurança:** política de severidade — alto ou crítico com evidência bloqueia e volta ao dev; médio e baixo viram sugestão registrada ou aceite explícito do operador. A varredura de segredos tem triagem (falsos positivos, aceite registrado). Agentes nunca imprimem segredos nem commitam credenciais.
- **Lembrete da fila humana:** se algo espera o operador há mais de 8 h, um lembrete por dia na thread, sem desbloqueio automático. Notificação fora da sessão (via MCP do runtime) é opcional.
- **Métricas que voltam do original:** aprovação no QA na primeira tentativa (FPY), estimativa de duração por task × realizado, faixas de expectativa configuráveis na página local, diagnóstico de cauda de tempo, exclusão de demandas marcadas como teste.
- **Calibração de modelos:** critérios de troca documentados (subir de modelo por retrabalho, descer por custo sem ganho), dev e QA em famílias de modelo diferentes como recomendação padrão, benchmarks só com fonte e data, tabela local de preços editável e datada.
- **Testes do kit:** `unittest` da stdlib em Linux, Windows e macOS no CI; testes **nunca** tocam o banco ou a pasta de dados reais (uma guarda compara o diretório antes e depois); caminho de banco configurável usado como sandbox; CI com verificação de termos corporativos e caminhos absolutos; CI obrigatório nos PRs do próprio kit.
- **Instalação do adaptador:** nunca sobrescreve a configuração do usuário sem backup; permissões mínimas declaradas e conferidas pelo `doctor`. Bloqueio por política do runtime conta como falha operacional, não de qualidade.
- **Escritor único no banco** (transações `BEGIN IMMEDIATE`) e vocabulário fechado de estados e eventos.
- **Atlas:** um por projeto, guardado no banco, reaproveitado e atualizado a cada demanda, com divergências do código reportadas. Exportado em Markdown, HTML estático e `.drawio`, gerados por stdlib.
- **Estilo:** respostas curtas no chat e prosa completa nos documentos (regra opcional por papel, para economizar tokens).
- **Consulta a vários agentes de uma vez** numa mesma mensagem, sem autorizar mudança de escopo.
- **Contexto do repositório:** resumo do projeto no banco, com export opcional de `AGENTS.md`.
- **Não portado:** tema visual de RPG, painel multi-sessão, histórico interno de ciclos do kit original e dicas de aprendizado para o operador.
- **Documentação pública:** README, quickstart, troubleshooting alinhado ao `doctor` e o diagrama do fluxo da §6.2.
