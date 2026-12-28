<!-- nowuseeme: kind=summary version=1 sha256=af736c60a6a48cd736153425b0e18d212aa3d1a582b9dc6b41ab6d28d4dd88ea -->
# Plano v1.0 — Now U See Me

## Contexto

A v0.x do kit Now U See Me está concluída (255 testes passando, mergeada em main em 2026-12-27). O núcleo Python está completo: store SQLite, diário, fluxo, serviço, board, relatório HTML, backup, doctor, uninstall, CLI, servidor MCP, adaptador Hermes com 9 perfis de agentes e skill `/now-u-see-me`, CI em Linux/Windows/macOS com Python 3.10 e 3.13.

O critério de saída da v1.0 (§16 do design): **matriz de paridade completa (190 capacidades) + `doctor` verde e roteiro de capacidades aprovado nos 3 runtimes (CI com simulações + execução real manual antes do release)**.

O produto desta demanda é o arquivo `docs/superpowers/plans/2026-12-27-v1.0-plan.md`, pronto para execução autônoma.

## Gaps confirmados (pré-mapeamento)

Antes do mapeamento completo pelo scout, as lacunas já visíveis no código são:

- **Adaptadores:** só `adapters/hermes.py` existe. Sem Claude Code, sem Codex.
- **Sistema de skills:** apenas a skill `/now-u-see-me` (entrada). Sem skills por papel, sem router determinístico, sem lint no CI, sem catálogo.
- **Pipeline de publicação:** o CI atual (`ci.yml`) faz testes e build, mas não tem job de release nem publicação no PyPI.
- **Doctor no CI:** o CI não roda `doctor` como etapa verificada nas 3 plataformas.
- **Sessão automática modo B:** aprovação no board disparando sessão headless não implementada.
- **Roteiro de capacidades:** sem testes de CI que simulem os runtimes e verifiquem contratos.

## Escopo

**Dentro:**
- Mapeamento exato dos 190 itens da matriz de paridade via scout (card `tas_934e487b21db`)
- Adaptador Claude Code (perfis, MCP, hooks, matriz de capacidades no banco)
- Adaptador Codex (idem)
- Sistema de skills por papel: skills comuns + por papel distribuídas no pacote, router determinístico por código, lint no CI, catálogo de terceiros com pin de commit e scan de licença
- Sessão automática modo B: aprovação/recusa no board dispara sessão headless (Hermes); modo A permanece ativo quando modo B não for suportado
- CI: job de release disparado por tag `v*` com SemVer automático (Conventional Commits), changelog gerado, publicação no PyPI e criação de GitHub Release
- CI: `doctor` rodando e retornando exit 0 nas 3 plataformas (Linux/Windows/macOS)
- CI: simulações do roteiro de capacidades para Hermes, Claude Code e Codex (sem chaves de API)
- Checklist manual de capacidades antes do release (documento no banco, aprovado pelo operador)
- Arquivo de plano `docs/superpowers/plans/2026-12-27-v1.0-plan.md`

**Fora do escopo (§15 do design):**
- Uso não técnico
- Espelho externo de ida e volta
- Criptografia de backup
- Instaladores nativos (Windows/Homebrew)
- Validação com outros usuários além do operador

## Critérios de aceite

**AC-01** O arquivo `docs/superpowers/plans/2026-12-27-v1.0-plan.md` existe no repositório, cobre todos os gaps identificados pelo scout, contém tarefas com complexidade/impacto/risco e critérios de aceite verificáveis, e está pronto para execução autônoma.

**AC-02** O scout entregou o mapeamento dos 190 itens da matriz de paridade com status (implementado / pendente / fora de escopo) e evidência `path:linha` ou "não encontrado", gravado no banco (card `tas_934e487b21db` em `done`).

**AC-03** Adaptador Claude Code instalado; `nusm doctor` passa com esse runtime; matriz de capacidades registrada no banco com estados suportado/degradado/ausente.

**AC-04** Adaptador Codex instalado; `nusm doctor` passa com esse runtime; matriz de capacidades registrada no banco.

**AC-05** Skills por papel distribuídas no pacote (formato SKILL.md independente de runtime); router determinístico por código seleciona skills por task e as insere no pacote de contexto; lint de skills passa no CI.

**AC-06** Sessão automática modo B funciona no Hermes: aprovação/recusa no board dispara sessão headless que avança até o próximo ponto humano; quando o adaptador não suporta, cai para modo A e anota o motivo.

**AC-07** CI roda `nusm doctor` (exit 0) nas 3 plataformas e Python 3.10 + 3.13; falha no doctor = CI falha.

**AC-08** CI tem job de release disparado por tag `v*`: valida que `VERSION` casa com a tag, gera changelog com Conventional Commits, publica no PyPI (token via GitHub Secret), cria GitHub Release com artefatos e SHA-256.

**AC-09** CI tem job de simulações do roteiro de capacidades para os 3 runtimes; os testes não precisam de chaves de API e detectam quebra de contrato.

**AC-10** Checklist manual de capacidades (documento no banco, kind `summary`) aprovado pelo operador antes do release v1.0.

## Ordem de execução sugerida

```
Scout mapeia gaps (paralelo ao gate desta demanda)
  → Developer-agent produz o arquivo de plano v1.0 (AC-01)

Dentro do plano v1.0:
  Prioridade 1: Skills por papel + router (base para adapatadores usarem)
  Prioridade 2: Adaptadores Claude Code e Codex
  Prioridade 3: Sessão automática modo B
  Prioridade 4: CI — doctor, release, simulações de runtime
  Prioridade 5: Verificação final e checklist manual
```

## Regras de operação herdadas

- Nunca push; nunca commit/merge em `main` sem operador.
- Stdlib only no núcleo; testes isolam em `NUSM_HOME` temporário.
- Superfícies humanas (board, relatório, mensagens ao operador) em pt-BR; código e CLI em inglês.
- `python -m unittest discover -s tests -t . ` deve passar antes de cada commit.