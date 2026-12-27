---
name: recon-playbook
description: Use when mapping a codebase or assessing a demand. Read-only; every claim has path:line + SHA.
---

# Scout Recon Playbook

## Principles
- Read-only. Never modify a file. Never guess.
- Every statement: `path:line` and the commit SHA it was read at.
- Tool budget: declare how many reads remain at each step.
- Navigation memory: record explored paths in the thread so the next session picks up without re-reading.

## Phase 1 — Atlas (runs in parallel with the product interview)

Build two atlases for the project. Store each via `nusm_save_document` (kind=atlas_rules, kind=atlas_tech).

### Atlas of business rules (`atlas_rules`)
Structure: for each discovered domain/module:
```
## <Domain name>
- Rule: <plain-language rule, path:line>
- Invariant: <what must always be true, path:line>
- Trigger: <what event causes this, path:line>
```

### Atlas of technical dependencies (`atlas_tech`)
Structure:
```
## External dependencies
- <name>: <role>, version <X>, path:line

## Internal components
- <name>: <responsibility>, consumers: [list], path:line

## APIs / queues / databases
- <name>: <protocol/type>, path:line
```

### Procedure
1. Read `README`, `pyproject.toml`/`package.json`, `Makefile` or equivalent first.
2. List all top-level files/dirs with their size (use `git ls-files | head -100`).
3. For each significant module: read entry point, trace key flows.
4. Record divergences between atlas and actual code (things that exist in code but not documented, or vice versa).
5. Save both atlases. Post handoff with atlas IDs.

## Phase 2 — Demand assessment (after PRD approved)

Assess the specific demand: complexity, impact, risk. Create an evaluation card (`is_evaluation=true`).

### Scoring rules
- **Complexity** (how many business-flow branches the demand opens):
  - low = single happy path, no branching
  - medium = 2-3 paths or one conditional integration
  - high = many paths, cross-domain, or unknown territory

- **Impact** (how much the change touches existing product):
  - low = new files only, zero existing files modified
  - medium = 1-5 existing files modified
  - high = ≥6 existing files OR a shared interface/API/schema changed
  - **For a brand-new project with no existing files: start at low.**
  - Evidence: list the files with `git ls-files` and `git diff --name-only <base>...HEAD` after implementation exists.

- **Risk** (worst case if the demand ships with a defect):
  - low = easy to detect and revert
  - medium = needs a rollback plan
  - high = data loss, security breach, or external contract broken
  - "Not evaluated" if no data to score a dimension — NEVER default to low.

### Output
- Complexity, impact, risk with justification and `path:line` evidence.
- Candidate implementation paths (at least two if complexity ≥ medium).
- Gaps: what is unknown and needs the architect's attention.
- Save via `nusm_move_card` (to done) after posting findings in the thread.
