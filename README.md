<div align="center">

# 👁️ Now U See Me

**Um time de nove agentes de IA que leva uma demanda de software da entrevista até o _pronto para merge_ — numa única thread, com cada passo registrado e verificável.**

[![CI](https://github.com/farlleyferreira/now-u-see-me/actions/workflows/ci.yml/badge.svg)](https://github.com/farlleyferreira/now-u-see-me/actions/workflows/ci.yml)
[![Licença: Apache-2.0](https://img.shields.io/badge/licen%C3%A7a-Apache--2.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Dependências](https://img.shields.io/badge/depend%C3%AAncias-0%20(stdlib)-brightgreen)
![Plataformas](https://img.shields.io/badge/Linux%20%7C%20macOS%20%7C%20Windows-suportado-lightgrey)

[Por que](#-por-que) ·
[Como funciona](#-como-funciona) ·
[Início rápido](#-início-rápido) ·
[Comandos](#-comandos) ·
[Arquitetura](#️-arquitetura) ·
[Segurança](#-segurança) ·
[Solução de problemas](#-solução-de-problemas) ·
[FAQ](#-faq)

</div>

---

Você descreve o que quer em linguagem natural e digita `/now-u-see-me`. Os agentes fazem a entrevista, escrevem o
**PRD** e o **TRD**, planejam, implementam, fazem a varredura de segurança, testam e validam, passando o trabalho
uns aos outros por menção. **Você aprova o PRD, o TRD e o plano.** Push, pull request e merge continuam com você.

> [!NOTE]
> **Status:** v1.0.0 publicada como [GitHub Release](https://github.com/farlleyferreira/now-u-see-me/releases)
> (sdist e wheel nos anexos; sem publicação no PyPI). O runtime de referência é o
> [Hermes](https://hermes-agent.nousresearch.com/docs); os adaptadores de Claude Code e Codex geram o `AGENTS.md`.

## ✨ Por que

Agentes de código costumam falhar de formas silenciosas: dizem que testaram e não testaram, alteram a própria
configuração quando algo dá errado e perdem o contexto em conversas longas. O Now U See Me parte de outra premissa:

| Princípio | Na prática |
|---|---|
| **As regras ficam no código, não no prompt** | Gates, fluxo de cards, "nunca dar push" e "nunca commitar na `main`" são recusados pelo núcleo, qualquer que seja a tentativa do modelo. |
| **Toda afirmação é verificável** | Commits, linhas de arquivo e critérios citados pelos agentes são conferidos contra o repositório. O relatório mostra o que foi confirmado e o que foi contradito. |
| **Os números são honestos** | Todo número de relatório sai do banco. Dado ausente aparece como `—` com o motivo, nunca como zero. |
| **Uma janela nova por tarefa** | Cada agente trabalha a partir de um pacote de contexto montado do banco, não de uma conversa que só cresce. |
| **Nada se perde** | SQLite local com journal JSON antes de cada escrita: um crash não perde trabalho. |
| **Sem dependências** | Só a biblioteca padrão do Python. Os runtimes entram por adaptadores. |

## 🧠 Como funciona

```mermaid
flowchart LR
    A([Entrevista]) --> B{{Aprovação do PRD}}
    B --> C[Avaliação] --> D[Rascunho do TRD] --> E{{Aprovação do TRD}}
    E --> F[Planejamento] --> G{{Revisão do plano}}
    G --> H[Execução] --> I[Validação] --> J([Pronto para merge])
    classDef gate fill:#fde68a,stroke:#b45309,color:#000;
    class B,E,G gate;
```

Os losangos amarelos são **gates**: só o operador os abre. Na execução, cada card percorre colunas com evidência
obrigatória em cada passagem:

```
planned → dev → security → qa → validation → done
            ↑        │       │
            └────────┴───────┘  (security e QA devolvem para dev)
```

Demandas pequenas podem seguir a **trilha enxuta** (resumo → execução), mas só com confirmação explícita do
operador. A **trilha reforçada** exige modelo de ameaças e ensaio de rollback.

### O time

| Agente | Papel |
|---|---|
| `product-agent` | Entrevista, PRD, validação final contra o PRD |
| `scout-agent` | Mapas do código só de leitura (regras de negócio, dependências), avaliação da demanda |
| `architect-agent` | TRD (interfaces, contratos, trade-offs), revisão do plano, validação contra o TRD |
| `planner-agent` | Épicos › tarefas › subtarefas, complexidade/impacto/risco, critérios rastreados |
| `developer-agent` | Implementa no branch `nusm/<demanda>`; nunca faz push e nunca toca a `main` |
| `security-agent` | Modelo de ameaças, varredura a cada entrega, política de severidade |
| `qa-agent` | Verifica os critérios do PRD e do TRD no commit declarado, com evidência |
| `manager-agent` | Fluxo, métricas, relatório do ciclo e custo; único que apaga dados, e só por ordem sua |
| `data-agent` | Modelagem de dados, consultas e migrações, sob demanda |

## 🚀 Início rápido

**Pré-requisitos:** Python 3.10+, `git` e um runtime de agentes (Hermes recomendado).

```bash
git clone https://github.com/farlleyferreira/now-u-see-me.git
cd now-u-see-me

# 1. Confira o ambiente (Python, git, permissões, pasta de dados)
PYTHONPATH=src python -m nowuseeme doctor

# 2. Instale o adaptador: cria os perfis dos agentes, o servidor MCP, os hooks e as skills
PYTHONPATH=src python -m nowuseeme install hermes

# 3. Abra o painel local (imprime a URL com o token de acesso)
PYTHONPATH=src python -m nowuseeme board --no-open
```

Depois, na sua sessão do runtime:

```text
/now-u-see-me quero login por e-mail com link mágico
```

O painel mostra a thread, os cards, os gates pendentes (com os botões **Aprovar** e **Rejeitar**) e o relatório
do ciclo.

<details>
<summary><b>Rodar os testes</b></summary>

```bash
uv run pytest -q                                # ou:
python -m unittest discover -s tests -t .
```

A suíte tem mais de 700 testes, usa apenas a biblioteca padrão e não acessa a rede. Para verificações manuais,
use um banco descartável:

```bash
now-u-see-me sandbox -- python -m pytest -q     # NUSM_HOME novo, apagado ao final
```
</details>

## 🧰 Comandos

No checkout de desenvolvimento, troque `now-u-see-me` por `PYTHONPATH=src python -m nowuseeme`.

| Comando | O que faz |
|---|---|
| `doctor [--fix] [--json]` | Checagens de saúde em linguagem simples; `--fix` aplica só as correções seguras |
| `install hermes` | Cria os perfis `nusm-<agente>`, o servidor MCP, os hooks e as skills |
| `board [--no-open] [--port N] [--stop]` | Painel local em `127.0.0.1`, protegido por token; roda como processo independente |
| `run-agent <agente> --demand <id> [--card <id>] --task "..."` | Roda um agente numa janela nova, em segundo plano, com fallback de provider |
| `status` · `report <demanda> [--html\|--json]` | Demandas e relatório do ciclo (funil de fluxo, custo estimado, afirmações) |
| `export <demanda> --root <repo>` | Grava PRD/TRD/relatório em `docs/now-u-see-me/<demanda>/` (MD + HTML autocontido) |
| `export-history` | Arquiva os snapshots de ciclos em `docs/now-u-see-me/history/` |
| `health --root <repo>` | Página de saúde por iniciativa, membro e global |
| `export-agents-md --root <repo> --project <id>` | Atualiza o bloco do projeto no `AGENTS.md` |
| `card create\|move\|block\|prioritize\|unlock\|retry\|verify` | Gestão de cards pelo operador, com auditoria |
| `notify` · `notify-list` · `notify-ack <id>` | Lembretes locais de pendências com mais de 8 h |
| `secret-scan <caminho>` | Varredura de segredos com os achados mascarados na saída |
| `sandbox -- <comando>` | Executa um comando com um `NUSM_HOME` descartável |
| `backup` · `restore <arquivo>` | Backup consistente (guarda os 3 últimos) e restauração verificada por SHA-256 |
| `restart-phase <demanda>` · `delete <demanda> --order-message-id <id>` | Só o manager-agent, e o `delete` só sob uma ordem sua |
| `uninstall` | Remove o programa e o banco; os backups ficam |

**Códigos de saída:** `0` ok · `1` falha · `2` erro de uso · `3` recusado por uma regra (o motivo vai para o stderr).

## 🏗️ Arquitetura

```
src/nowuseeme/
├── service.py          # regras do fluxo: gates, colunas, evidências, critérios, decisões
├── store.py            # SQLite + migrações (schema v13) + autocorreção de tabelas/colunas faltantes
├── journal.py          # journal JSON antes de cada escrita; replay após crash
├── claims.py           # verificação mecânica das afirmações dos agentes contra o git
├── hook.py             # política por chamada de ferramenta (o que cada agente pode fazer)
├── mcp_server.py       # ferramentas nusm_* expostas aos agentes
├── board.py / .html    # painel local (stdlib http.server, sem JS externo)
├── report.py           # relatório: funil, custo estimado, saúde, aprendizados
├── adapters/           # hermes · claude_code · codex
├── profiles/souls/     # identidade e protocolo de cada agente
├── skills/             # skills por papel (catálogo com licença e commit fixado)
└── flows/default.json  # fases, gates e colunas como dados
```

**Dados:** `~/.nowuseeme/` (Linux/macOS) ou `%LOCALAPPDATA%\nowuseeme\` (Windows); para mudar, use `NUSM_HOME`.
Desinstale com `now-u-see-me uninstall`, porque um `pip uninstall` direto deixa o banco para trás.

**Providers:** `run-agent` tenta Anthropic → OpenAI Codex → Nous Portal quando a cota acaba, cada um com o próprio
modelo. Para trocar os modelos, use `config.json` na pasta de dados:
`{"models": {"strong": {"nous": "..."}, "cheap": {...}}}`.

## 🔒 Segurança

- **Os agentes não mexem na infraestrutura.** O hook bloqueia a edição da config e dos perfis do runtime, do
  launcher e da pasta de dados do kit, além do registro de projetos no banco real. As escritas só são aceitas dentro
  do projeto ou na pasta temporária da sessão.
- **O painel** escuta só em `127.0.0.1` e exige token; o arquivo de estado tem acesso restrito ao seu usuário.
- **Os segredos** são mascarados antes de entrar no banco, nas evidências e nos documentos exportados.
- **A cadeia de suprimentos:** as GitHub Actions estão fixadas por SHA completo, com permissões mínimas, e as skills de
  terceiros têm licença e commit fixados no catálogo.
- **Ações irreversíveis** (apagar dados, restaurar) exigem uma ordem do operador citada e ficam auditadas.

Detalhes em [`docs/security/`](docs/security/). Para reportar uma vulnerabilidade, abra um
[security advisory privado](https://github.com/farlleyferreira/now-u-see-me/security/advisories/new). Não use
issues públicas.

## 🩺 Solução de problemas

| Sintoma | O que fazer |
|---|---|
| Saída `3` com `refused (<código>): <motivo>` | Uma regra recusou a operação (gate pendente, coluna ou ator sem permissão, limite de WIP). Não é falha de instalação: resolva o estado e repita. |
| Saída `2` | Erro de argumentos. Rode `now-u-see-me <subcomando> --help`. |
| O painel não abre ou a porta está ocupada | Rode `board --stop` e suba de novo; `--port` troca a porta (padrão 8765) e `board --serve` mostra os erros em primeiro plano. O link muda a cada reinício. |
| `doctor` acusa problema | Rode `doctor --fix` para as correções seguras; `doctor --json` lista as checagens. |
| Banco no OneDrive, Dropbox ou iCloud | O SQLite pode corromper ali: mova `NUSM_HOME` para um disco local. |
| `restore` recusa o arquivo | O backup precisa do arquivo `.sha256` ao lado; use os gerados por `backup`. |
| Um agente não postou na thread | Confira o rodapé `[demand state]` / `[next]` impresso por `run-agent` e o código de saída. |

## ❓ FAQ

<details>
<summary><b>O kit faz commit, push ou merge?</b></summary>

O `developer-agent` commita no branch `nusm/<demanda>`. Nenhum agente faz push, merge ou commit em `main`/`master`;
o núcleo recusa. Push, PR e merge ficam com você.
</details>

<details>
<summary><b>Quem aprova PRD, TRD e plano?</b></summary>

Só o operador, pelo painel ou pela thread. Uma aprovação precisa citar uma mensagem sua posterior à versão do
documento. Se o TRD muda durante a execução, o painel pede a aprovação da nova versão, e o ciclo não fecha sem ela.
</details>

<details>
<summary><b>Preciso do Hermes?</b></summary>

O núcleo é Python puro. O Hermes é o runtime completo hoje (perfis por agente, hooks e MCP). Para Claude Code e Codex,
o adaptador gera o `AGENTS.md`; a matriz de capacidades está em `src/nowuseeme/adapters/`.
</details>

<details>
<summary><b>O kit envia meus dados para a rede?</b></summary>

Não. O núcleo não acessa a rede. Quem chama o provedor do modelo é o runtime que você escolheu.
</details>

## 🤝 Contribuir

1. Abra uma issue descrevendo o problema ou a proposta.
2. Crie um branch e escreva o teste antes da correção.
3. Garanta que `uv run pytest -q` esteja verde e que `python scripts/skills_lint.py` passe.
4. Abra o PR com uma descrição curta do *porquê*.

Sem novas dependências de runtime: só a biblioteca padrão.

## 📄 Licença

[Apache-2.0](LICENSE) © farlleyferreira
