---
name: prd-gate-checklist
description: Use before submitting PRD for human approval. All items must pass.
---

# PRD Gate Checklist

Run before saving the PRD and advancing to gate 1. If any item fails, fix it first.

## Structural checks (enforced by code at gate time)
- [ ] Every acceptance criterion has a unique ID (`AC-NN`).
- [ ] Every criterion has: given/when/then format OR explicit input→output.
- [ ] All open decisions are answerable by the operator (no "TBD" that requires a designer or engineer to resolve).
- [ ] PRD is ≤ 120 lines (human version). Agent mirror has no limit.
- [ ] Track selection questions were answered before the track was fixed.

## Content checks (agent judgment)
- [ ] Problem statement answers: what, for whom, why now.
- [ ] Success metrics are measurable and have a baseline.
- [ ] Non-goals are listed (at least two).
- [ ] Scope boundary is explicit: what this demand does NOT cover.
- [ ] No technical solution prescribed (that is the architect's job).
- [ ] No invented data or assumptions — every claim from the interview or the scout's atlas.

## Before the gate
Save human PRD (`kind=prd`) and agent mirror (`kind=prd_agent`) separately.
Post the checklist result in the thread as a handoff message.
