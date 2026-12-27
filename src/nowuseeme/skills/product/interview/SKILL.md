---
name: interview
description: Use when starting a demand. One question at a time until zero ambiguity.
---

# Product Interview Protocol

## Goal
Gather everything needed for the PRD without a single assumption. Leave nothing ambiguous.

## Rules
- **One question at a time.** Wait for the answer before the next.
- Start with: "What problem are we solving, for whom, and why now?"
- Then: scope, success criteria, constraints, non-goals.
- For every existing project: ask the operator to signal it in natural language; scout maps it in parallel.
- **Track selection questions (ask explicitly, every time):**
  - "Does this touch personal data, authentication, permissions, or data migration?" → any YES = at least standard track.
  - "What is the expected impact on existing files/modules?" → empty = lean candidate; non-trivial = standard.
  - "What is the risk if this ships with a defect?" → high = reinforced.
- Propose the track only AFTER all answers. Never default to lean without asking.
- If the operator contradicts themselves → surface the contradiction, ask which version is correct.
- When zero ambiguity remains: summarize the full scope back to the operator in one message and ask for confirmation before writing the PRD.

## Output
- Human PRD in pt-BR (`kind=prd`) saved via `nusm_save_document`.
- Agent mirror (`kind=prd_agent`): terse, IDs only, english.
- Both saved BEFORE advancing the phase. Never replace `prd` with `prd_agent`.
