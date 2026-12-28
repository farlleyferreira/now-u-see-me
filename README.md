# Now U See Me

A team of nine AI agents that takes a software demand from interview to **ready for merge**, in a single thread,
started with a single command: `/now-u-see-me`.

You talk in natural language. The agents interview you, write the PRD and the TRD (Technical Reference Document),
plan, implement, scan for security issues, test, and validate — handing work to each other by mention. You approve
the PRD and the TRD. Push, pull request and merge stay with you.

> Status: **v0.1 in development** (Hermes runtime first). Not published yet.

## The team

| Agent | Role |
|---|---|
| `product-agent` | Interview, PRD, final validation against the PRD |
| `scout-agent` | Read-only code maps (business rules, technical dependencies), demand assessment |
| `architect-agent` | TRD: interfaces, contracts, trade-offs; plan review; validation against the TRD |
| `planner-agent` | Epics › tasks › subtasks, complexity/impact/risk, traced acceptance criteria |
| `developer-agent` | Implements the plan on a demand branch; never pushes, never touches `main` |
| `security-agent` | Threat model, scan after every delivery, severity policy |
| `qa-agent` | Verifies PRD and TRD criteria on the declared commit, with evidence |
| `manager-agent` | Flow, measurement, cycle report, cost; the only one who deletes data (on your order) |
| `data-agent` | Data modelling, queries, migrations — on demand |

## Principles

- **One source of truth:** a local SQLite database per installation. Every write goes through a JSON journal first,
  so a crash never loses work.
- **Rules enforced by code, not by prompts:** gates, card flow, "never push", "never commit on main" and the
  deletion policy are refused by the core, whatever a model tries.
- **Honest numbers:** every number in a report is computed from the database; no data shows `—`, not zero.
- **Fresh window per task:** each agent works from a context packet assembled from the database, not from a long
  conversation.
- **Runtime-agnostic core:** Python standard library only. Runtimes plug in through adapters.

## Install (development)

```bash
git clone <this repo> && cd nowuseeme
python -m unittest discover -s tests -t .      # 100+ tests, stdlib only
PYTHONPATH=src python -m nowuseeme doctor
PYTHONPATH=src python -m nowuseeme install hermes
hermes -p nowuseeme                             # then type: /now-u-see-me <what you want>
```

## Commands

| Command | What it does |
|---|---|
| `now-u-see-me doctor` | Plain-language health checks |
| `now-u-see-me install hermes` | Creates the dedicated `nowuseeme` Hermes profile (MCP server, hooks, skills) |
| `now-u-see-me run-agent <agent> --demand <id> --task "..."` | Runs one agent on one task in a fresh window; runs in the background with no console window on Windows by default (`--window` to show it for debug) |
| `now-u-see-me status` / `report <demand>` | Demands and the cycle report |
| `now-u-see-me export <demand> --root <repo>` | Writes PRD/TRD/... into `docs/now-u-see-me/<demand>/`; your edits come back as new versions |
| `now-u-see-me backup` / `restore <file>` | Consistent backups, the 3 most recent are kept |
| `now-u-see-me uninstall` | Removes the program and the database (backups are kept) |

Exit codes: `0` ok · `1` failure · `2` usage error · `3` refused by a rule.

## Data

Linux/macOS: `~/.nowuseeme/` · Windows: `%LOCALAPPDATA%\nowuseeme\` · override with `NUSM_HOME`.
Do not put it inside OneDrive/Dropbox/iCloud: SQLite files can get corrupted there (`doctor` warns).

Uninstalling with `pip uninstall` directly cannot run our code and leaves the database behind; use
`now-u-see-me uninstall`.

## Quickstart

Tudo abaixo usa o comando do CLI (`now-u-see-me`); no checkout de desenvolvimento, rode com
`PYTHONPATH=src python -m nowuseeme ...`.

```bash
PYTHONPATH=src python -m nowuseeme doctor          # verifica Python, git, permissões e dados
PYTHONPATH=src python -m nowuseeme install hermes  # cria o perfil Hermes com MCP, hooks e skills
PYTHONPATH=src python -m nowuseeme board --no-open # sobe o painel local e imprime a URL
PYTHONPATH=src python -m nowuseeme run-agent product-agent --demand <demand> --task "Iniciar a entrevista"
```

Fluxo de execução por card (com o painel aberto ou pela thread do agente host):

```bash
now-u-see-me run-agent developer-agent --demand <demand> --card <card> --task "Implementar o card"
now-u-see-me run-agent security-agent  --demand <demand> --card <card> --task "Revisar o commit"
now-u-see-me run-agent qa-agent        --demand <demand> --card <card> --task "Testar o card"
now-u-see-me card move <card> done     # operador: planned->dev ou validation->done
```

Saídas e manutenção:

```bash
now-u-see-me status                     # lista demandas (--json para saída estruturada)
now-u-see-me report <demand>            # relatório do ciclo (--html ou --json)
now-u-see-me report --kit-history       # ciclos do próprio kit (is_kit_cycle=1)
now-u-see-me export <demand> --root <repo>   # grava docs/now-u-see-me/<demand>/ (MD + HTML)
now-u-see-me export-history             # exporta snapshots de ciclos para docs/now-u-see-me/history/
now-u-see-me secret-scan <caminho>      # varredura mascarada de segredos (exit 0 limpo, 1 achou)
now-u-see-me backup                     # backup consistente do banco (mantém os 3 últimos)
now-u-see-me restore <arquivo>          # restaura backup verificado (salva o estado anterior antes)
```

O CLI também expõe `mcp` (servidor MCP via stdio), `hook` (lê payload JSON de hook pelo stdin),
`delete <demand> --order-message-id <id>` (manager-agent, sob ordem do operador) e
`restart-phase <demand>` (manager-agent, fases abertas).

## Troubleshooting

- **Exit code `3` (`refused (<código>): <motivo>`)**: uma regra recusou a operação — gate pendente,
  coluna/ator sem permissão, limite de WIP ou papel inválido. Leia o motivo no stderr; não é falha de
  instalação. Corrija o estado (ex.: aprovação do gate pelo operador) e repita.
- **Exit code `2`**: erro de uso/argumentos (ex.: `report` sem `<demand>` e sem `--kit-history`).
  Rode `now-u-see-me <subcomando> --help`.
- **Exit code `1`**: falha de execução ou verificação; mensagem vai para o stderr sem stack trace.
- **`doctor` acusa problema**: rode `now-u-see-me doctor --fix` para os itens seguros de correção;
  `doctor --json` retorna `schema_version=1` e a lista de checagens.
- **Painel não abre ou porta ocupada**: `now-u-see-me board --stop` e suba de novo; use
  `now-u-see-me board --port <porta>` para trocar a porta (padrão 8765) ou `board --serve` para rodar
  em primeiro plano e ver os erros.
- **Banco em OneDrive/Dropbox/iCloud**: SQLite pode corromper; mova `NUSM_HOME` (ou a pasta de dados)
  para disco local. `doctor` avisa.
- **`restore` recusa o arquivo**: o backup precisa do sidecar `.sha256`; use os arquivos gerados por
  `now-u-see-me backup` (backups automáticos de migração também geram o sidecar).
- **Agente não posta na thread**: confira o rodapé `[demand state]`/`[next]` impresso por `run-agent`
  e o exit code; em falha, a saída do runtime aparece no texto do comando.
- **Testes**: `python -m unittest discover -s tests -t .` (ou `uv run pytest`); a suíte usa apenas a
  biblioteca padrão e não acessa a rede.

## FAQ

- **Onde ficam os dados?** Linux/macOS: `~/.nowuseeme/`; Windows: `%LOCALAPPDATA%\nowuseeme\`;
  sobrescreva com `NUSM_HOME`.
- **Quem aprova PRD, TRD e o gate de plano?** Só o operador, pelo painel ou pela thread; o host
  registra a decisão. Enquanto o gate está pendente, mover cards para execução é recusado.
- **Como desfazer uma fase?** `now-u-see-me restart-phase <demand>` (manager-agent, apenas fases
  abertas). A operação gera entrada no journal.
- **Como apagar uma demanda?** `now-u-see-me delete <demand> --order-message-id <id>` — somente o
  manager-agent executa, e só sob ordem explícita do operador.
- **O kit faz commit, push ou merge?** O developer-agent commita no branch `nusm/<demand>` do
  worktree; nenhum agente faz push, merge ou commit em `main`/`master`. Push, PR e merge são seus.
- **Como exportar documentos para o repositório?** `now-u-see-me export <demand> --root <repo>`
  grava `docs/now-u-see-me/<demand>/` em Markdown e HTML autocontido (sem CDN/dependências
  externas); suas edições voltam como novas versões. `export-history` arquiva snapshots de ciclos.
- **Preciso do Hermes para rodar?** O núcleo é Python stdlib; o runtime entra por adaptadores.
  Hoje o CLI instala `hermes` (`install hermes`); o adaptador Codex gera `AGENTS.md` e tem matriz de
  capacidades documentada em `src/nowuseeme/adapters/codex.py` (avaliada por documentação pública,
  sem verificação em runtime: headless/hooks/isolated_windows/thread_mentions degradados, quota e
  modelo por papel ausentes).
- **O kit envia meus dados para a rede?** O núcleo não acessa a rede; o runtime escolhido (ex.:
  Hermes) é quem chama o provedor do modelo. `secret-scan` mascara os achados na saída.

## License

Apache-2.0.
