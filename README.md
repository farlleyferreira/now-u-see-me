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

## License

Apache-2.0.
