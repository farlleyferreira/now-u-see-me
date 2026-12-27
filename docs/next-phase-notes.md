# Anotações do operador para a próxima fase (v0.x)

Analisar e discutir junto com o restante do planejamento da próxima fase. Nada aqui foi implementado ainda.
Origem: teste de saída da v0.1 com 5 sites (2026-12-26).

1. **Documentos para aprovação** — o operador aprova os documentos para humanos (PRD, TRD, resumo), em português
   ou na língua do sistema, não as versões para agentes (`prd_agent`, `trd_agent`).
2. **Relatório do manager em HTML** — o relatório de ciclo deve ser uma página HTML.
3. **Navegação entre demandas no board** — a caixa de seleção no topo é ruim; pensar uma navegação melhor
   (lista lateral, filtros por projeto/estado etc.).
4. **Idioma das superfícies humanas** — board e documentação para humanos sempre em português ou na língua do
   sistema (hoje estão em inglês).
5. **Tasks sem janela de console** — cada `run-agent` abre uma janela de console no Windows; rodar em segundo
   plano, sem janela, mantendo a visibilidade pelo board e pelas sessões dos perfis `nusm-*`.
   *(Feito na v0.x — Tasks 9 e 10: `CREATE_NO_WINDOW` por padrão no Windows e flag `--window` para depuração.)*
6. **Impacto calculado como alto em tudo** — os agentes trataram impacto como "importância para o produto", não
   como "o quanto a mudança mexe no produto existente". Para projetos novos, o impacto deve começar baixo.
   Causa: as escalas de complexidade/impacto/risco não estão definidas nos perfis e nada no código confere a nota.
   Ideia: a nota de impacto vem com a lista de arquivos/módulos já existentes que a task altera, conferida no git
   (lista vazia → impacto baixo).
7. **Quem avalia complexidade, impacto e risco** — deveria ser o scout (com evidência no código), conferido pelo
   manager; não o product-agent, o planner ou o architect. No teste, o scout não participou e o manager não revisou.
   Erro do assistente: atribuiu a fase `assessment` ao architect e deixou quem cria o card dar as notas.
   Ideia: scout já na v0.1/v0.x como único avaliador; o sistema recusa notas que não venham dele; o manager confere
   antes da execução.
8. **"Não inventar" não foi cumprido** — a regra existe nos perfis, mas classificações sem definição passaram sem
   pergunta. Levar para o código o que puder ser conferido (como já feito com aprovações e evidências).
9. **Desenvolvimento muito lento** — o bakery-landing (2 arquivos estáticos) levou 15 min. Medido no banco:
   ~9,3 min são tempo de modelo (85 chamadas: product 23, qa 33, developer 15, security 9, manager 5) e ~5,7 min
   são sobrecarga (abrir uma sessão Hermes nova por agente, turnos do host, um processo Python por evento de hook).
   Causas prováveis: tudo em sequência e passando pelo host; QA com 33 chamadas para uma página estática; Sonnet em
   todos os papéis; todo contexto relido a cada sessão. A investigar: execução direta agente→agente sem voltar ao
   host, paralelizar tasks independentes, modelo barato onde couber, limite de chamadas por papel proporcional à
   complexidade, hook em processo persistente.
10. **Marcação "por procuração" falhou no teste** — as 8 decisões dos 5 sites foram tomadas pelo assistente, mas
    ficaram gravadas como do operador (`by_proxy=0`). Causa provável: o servidor MCP do host é de longa duração e lê
    `proxy_mode` só ao iniciar, antes de o modo ser ligado. Corrigir: ler a configuração a cada decisão. Decidir se as
    8 decisões devem ser corrigidas no banco.
11. **QA aceitou verificação estática** — no todo-app, o AC-08 (estado sobrevive ao recarregar) foi marcado como
    verificado por leitura de código, sem teste real. Critério verificado deveria exigir um teste executado.
12. **Épicos não fecham** — no todo-app os 3 épicos ficaram em `planned` com todas as tasks prontas.
13. **Quedas simuladas não testadas** — o critério da v0.1 inclui "zero perda de estado em quedas simuladas";
    o teste dos 5 sites não simulou quedas.
14. **IMPERATIVO — agentes em modo caveman** — forçar todos os agentes a usar o caveman (skill `caveman` já
    instalada no Hermes: `~/AppData/Local/hermes/skills/caveman`; plugin `caveman@caveman` no Claude Code) para
    reduzir tokens. A definir na discussão: aplicar à comunicação entre agentes, handoffs, documentos para agentes e
    raciocínio; manter fora do caveman o que é para humanos (mensagens ao operador, PRD/TRD/resumo humanos, board,
    relatório), que segue claro e na língua do sistema; respeitar as exceções de clareza da própria skill (avisos de
    segurança, ações irreversíveis). Medir a redução real de tokens contra o teste dos 5 sites.
