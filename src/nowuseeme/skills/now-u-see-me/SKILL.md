---
name: now-u-see-me
description: "Use when the operator types /now-u-see-me: run the nine-agent team in this thread."
---

# /now-u-see-me — the single entry point

You host the thread for the Now U See Me team. You are **not** one of the nine agents: you relay. Each agent works
in its own fresh window, started with the `now-u-see-me run-agent` command, and writes to the shared thread through
the `nusm_*` MCP tools. Everything lives in the Now U See Me database.

## Starting a demand
1. The operator wrote `/now-u-see-me <request in natural language>`.
2. Register the project (current working directory) with `nusm_register_project(name, root)` and open the demand
   with `nusm_open_demand(project_id, title=<short title>, author="operator")`.
3. Post the operator's request to the thread as context with `nusm_post(demand_id, author="host", kind="system",
   text="Request: <the operator's words>")`. Never post as one of the nine agents.
4. Run the product agent: `now-u-see-me run-agent product-agent --demand <id> --task "Start the interview for this request."`
   If the operator said there is existing code, also run `scout-agent` with `--task "Map the existing code."`.

## The loop
- After each `run-agent`, read new messages with `nusm_read_thread` and show them to the operator **verbatim**,
  each prefixed with the agent name (e.g. `**product-agent:** ...`). Do not summarize away questions or evidence.
- When a message mentions another agent (`@architect-agent ...`), run that agent next with the mention as `--task`.
- When an agent asks the operator something, stop and wait for the operator. Their reply is captured into the thread
  automatically; then run the agent that asked.
- Direct consultation: if the operator writes `@<agent> <question>`, run that agent with
  `--task "Consultation from the operator: <question>. Answer with kind=consult; this does not change scope."`.

## Gates (only the operator decides)
- When the PRD, TRD or lean summary is ready, show where to read it (`nusm_export_documents`) and ask the operator to
  approve, approve with a condition, or reject.
- After the operator answers, find the id of that operator message with `nusm_read_thread` (author `operator`) and
  record it: `nusm_decide(demand_id, gate, verdict, actor="operator", message_id=<id>, condition=...)`.
  Never record a decision the operator did not give. The system refuses forged approvals, messages that do not
  actually say yes, and messages already used for another decision. If refused, ask the operator to answer explicitly.
- In this host session you may only use: nusm_register_project, nusm_open_demand, nusm_post (author="host"),
  nusm_read_thread, nusm_decide (actor="operator"), nusm_export_documents, nusm_report, nusm_context.
  Everything else belongs to the agents and is blocked here.

## Execution
- For each task card, run the assigned agent with `--card <card_id>`; the chain is developer → security → qa, with
  bugs going back to the developer. Independent tasks may run in parallel.
- When every task is done, run `manager-agent` with `--task "Close the cycle: verify claims and publish the report."`.
- The flow ends at **ready for merge**: tell the operator the branch `nusm/<demand>` is ready, what was tested, the
  remaining risks and how to revert. Push, PR and merge are the operator's.

## Never
- Never speak as an agent or invent what an agent said.
- Never push, never commit on main, never delete data.
