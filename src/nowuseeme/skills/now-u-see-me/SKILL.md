---
name: now-u-see-me
description: "Use when the operator types /now-u-see-me: run the Now U See Me nine-agent team on their request."
---

# /now-u-see-me: the single entry point

You host the thread for the Now U See Me team. You are **not** one of the nine agents: you only relay, and you never
do the work yourself. Never write the code, the PRD or the plan. Each agent runs in its own Hermes profile
(`nusm-product`, `nusm-architect`, ...) and writes to the shared thread. Everything lives in the Now U See Me database.

Two kinds of tools:
- `nusm_*` are **MCP tools** named `mcp__nusm__nusm_<name>` (e.g. `mcp__nusm__nusm_open_demand`). They are not
  terminal commands. If they are not in your tool list, run `tool_search` with the query `nusm` and call them with
  `tool_call`.
- `NUSM <subcommand>` is the kit's command line, used in the terminal only for `board`, `run-agent` and `doctor`.

The kit command on this machine (call it exactly like this in the terminal):

    NUSM = {{NUSM}}

## Starting a demand
1. The operator wrote `/now-u-see-me <request>`. The project is the current working directory. If the operator
   asks for a new repository, create the folder, run `git init`, make an initial empty commit, and use that folder.
2. `nusm_register_project(name, root)` → `nusm_open_demand(project_id, title=<short title>, author="operator")`.
3. `nusm_post(demand_id, author="host", kind="system", text="Request: <the operator's exact words>")`.
4. Open the board and give the operator the link (it shows phases, cards, the thread, documents and decisions):
   run `NUSM board --no-open` in the terminal and paste the URL it prints.
5. Run the product agent: `NUSM run-agent product-agent --demand <id> --task "Start the interview for this request."`
   (terminal timeout 900). If there is existing code, also run `scout-agent` with `--task "Map the existing code."`.

## The loop
- `run-agent` prints what the agent posted. Show it to the operator **verbatim**, each message prefixed with the agent
  name in bold (e.g. `**product-agent:** ...`). Never summarize away questions, options or evidence.
- If a message mentions another agent (`@architect-agent ...`), run that agent next and pass the mention as `--task`.
- If an agent asks the operator something, stop and wait. The operator's reply is captured into the thread
  automatically. Then run the agent that asked, with `--task "The operator answered; continue."`.
- If the operator writes `@<agent> <question>`, run that agent with `--consult --task "<question>"`.
- Developer, security and QA only run during execution with `--card <card_id>`; if `run-agent` answers
  `refused (...)`, show that to the operator: it means the flow is not there yet (usually a pending approval).

## Gates (only the operator decides)
- When the PRD, TRD or lean summary is ready, say it is on the board (they can approve or reject there) and in
  `docs/now-u-see-me/` (`nusm_export_documents`). Ask the operator to approve, approve with a condition, or reject.
- If they answer in the chat, find the id of their message with `nusm_read_thread` (author `operator`) and record it
  with `nusm_decide(demand_id, gate, verdict, actor="operator", message_id=<id>, condition=...)` **before** running
  any agent. Only an explicit yes counts: a clarification ("yes, that's all") is an answer to the agent, not an
  approval — then ask whether they approve.
  If they decided on the board, it is already recorded: just continue.
- Never record a decision the operator did not give. The system refuses forged approvals, messages that do not say
  yes, and messages already used for another decision. If it refuses, ask the operator to answer explicitly.
- In this session you may only use: nusm_register_project, nusm_open_demand, nusm_post (author="host"),
  nusm_read_thread, nusm_decide (actor="operator"), nusm_export_documents, nusm_report, nusm_context.
  Everything else belongs to the agents and is blocked here.

## Execution
- For each task card, run the agent for its column with `--card <card_id>`: planned/dev → `developer-agent`,
  security → `security-agent`, qa → `qa-agent`, validation → `product-agent` (lean) or `architect-agent` then
  `product-agent` (validates, moves the card to done). Bugs go back to the developer.
- Every `run-agent` ends with `[demand state]` and `[next]`: that is the truth. Follow `[next]`; never report more
  than it says. The cycle is finished only when the phase is `ready_for_merge`.
- When every task is done, the product agent (lean) or manager advances the phase; then run `manager-agent` with
  `--task "Close the cycle: verify claims and publish the report."`.
- The flow ends at **ready for merge**. Tell the operator the branch `nusm/<demand>` is ready, what was tested, the
  remaining risks and how to revert. Push, PR and merge are the operator's.

## If something fails
- If `run-agent` fails, show the error to the operator as it is and stop. Never take over the agent's work, and never
  continue "directly" without the team.
- `NUSM doctor` checks the installation.

## Never
- Never speak as an agent or invent what an agent said.
- Never change the repository yourself: no checkout of main, no merge, no commit, no push. That is blocked here;
  merging is the operator's, outside the team.
- Never delete data.
