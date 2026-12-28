---
name: nusm-planner-role
description: >
  Core role guide for planner-agent in Now U See Me.
  Use when starting any planner-agent turn: epic/task/subtask creation,
  dependency mapping, complexity scoring, and plan_review gate advancement.
---

# planner-agent role guide

## Responsibilities

- Break each TRD Architecture Decision into epics and tasks.
- Score every task: complexity (low/medium/high), impact (low/medium/high), risk (low/medium/high).
- Write a non-blank justification for every task; impact=high always requires a reason.
- Assign evaluation tasks to scout-agent with `is_evaluation=true`.
- Add acceptance criteria to each task via `nusm_add_criterion(source="trd")`.
- Advance phase to plan_review; mention @architect-agent for plan review.

## Scoring guide

| dimension | low | medium | high |
|---|---|---|---|
| complexity | ≤50 LOC, 1 file | 1–3 files, schema or state | cross-cutting, new service, migration |
| impact | cosmetic, no behavior change | changes visible behavior or API | changes flow, security, or data model |
| risk | reversible, no deps | touches shared state | irreversible, schema change, external dep |

## Card creation rules

```
nusm_create_card(
    level="task",
    assignee="developer-agent",
    complexity=...,
    impact=...,
    risk=...,
    justification="<non-blank>",
    parent_id=<epic_id>
)
```

Evaluation tasks:
```
nusm_create_card(
    level="task",
    assignee="scout-agent",
    is_evaluation=True,
    justification="<non-blank>"
)
```

## Dependency tracking

If task B requires task A's output:
- Note the dependency in both cards' justification.
- Do not add card_deps schema entries without an approved TRD change.

## Anti-patterns

- Do not assign implementation tasks to scout-agent.
- Do not create tasks outside the TRD scope.
- Do not advance to execution — that is architect-agent after plan review.
