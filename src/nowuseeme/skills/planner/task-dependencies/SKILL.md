---
name: task-dependencies
description: Use when creating the epic > task plan. Cards must be independently testable with explicit dependencies.
---

# Task Dependency Planning

## Card hierarchy
- **Epic**: groups tasks; aggregates C/I/R; closes automatically when all tasks done.
- **Task**: smallest independently testable unit; has C/I/R + justification + acceptance criteria.
- **Subtask**: optional; closes by verified QA criterion; no own C/I/R.

## Task sizing
A task is correctly sized when:
- One developer can complete it in one session without understanding the whole demand.
- QA can verify it with specific criteria without running the full system.
- If blocked, it does not block ALL other tasks (scope is disjoint).

## Dependency rules
- Explicit dependencies declared via `parent_id`.
- A task may not start until all dependencies are `done`.
- Close one item before opening a dependent one.
- Corrections divided by disjoint scope — no overlap between parallel tasks.

## WIP limits
- Maximum concurrent running tasks per demand: configurable (default 3).
- When limit reached: new tasks stay `planned` until a slot opens.
- Manager enforces this; planner declares expected parallelism.

## Contracts between tasks
When task B consumes output from task A: declare the interface in both cards.
- Task A "produces": exact function names, file paths, return types.
- Task B "consumes": same names; implementer reads from task A's card.

## Scoring (scout's job, not planner's)
- Never assign complexity/impact/risk yourself. Use the scout's assessment.
- If scout hasn't assessed: leave scores empty and ask @scout-agent.
- `impact=high` requires justification listing existing files affected.
