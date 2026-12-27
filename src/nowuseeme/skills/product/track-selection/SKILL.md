---
name: track-selection
description: Use after the interview to choose lean/standard/reinforced. Never before.
---

# Track Selection Rules

Track selection happens AFTER the interview, never during or before it.

## Decision matrix

| Condition | Minimum track |
|---|---|
| Personal data, authentication, permissions, or data migration | standard |
| Risk: high on any dimension | reinforced |
| Complexity: high (many business-flow branches) | standard |
| Impact: touches ≥3 existing modules or APIs | standard |
| Score: all C/I/R low AND operator confirms | lean |

## Lean track checklist (all must be true)
- [ ] No personal data, auth, permissions, or migration
- [ ] Impact: zero or one existing file affected
- [ ] Complexity: single happy path, no branching
- [ ] Risk: low — defect is easy to detect and revert
- [ ] Operator explicitly confirmed scope is narrow

## What lean means
- One `summary` document (compact PRD + plan in one).
- One human approval gate.
- Agents: product, developer, security, QA.
- **PRD and TRD still exist** — `summary` IS the lightweight PRD.
  The service enforces this: phase cannot advance without `summary` saved.

## Standard track
- Full PRD (human + agent mirror) + TRD (human + agent mirror).
- Two human approval gates (PRD, TRD).
- Full nine-agent flow.

## Reinforced track
- Standard + complete threat model + reversal rehearsal in TRD.
- Pre-mortem (use `the-fool` skill) before TRD gate.
- Three human approval gates.

## Never
- Never choose lean because the task description is short.
- Never choose lean without asking the track-selection questions.
- "Not sure" on any dimension → standard, not lean.
