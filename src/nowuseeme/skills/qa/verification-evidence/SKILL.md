---
name: verification-evidence
description: Use when verifying acceptance criteria. Every criterion requires execution evidence, never static reading.
---

# QA Verification Evidence Protocol

## Core rule
**A criterion is verified only by running it.** Reading code and concluding it "looks correct" is not verification.
If a criterion cannot be executed in the current environment, mark it `failed` with reason "not executable" — never `verified`.

## Evidence format for each criterion

```
AC-NN: <criterion text>
Command: <exact command run>
Output:
  <relevant lines of actual output — not truncated, not paraphrased>
Result: PASS | FAIL
Commit: <SHA of the commit being verified>
```

Recorded via `nusm_add_evidence` (kind=test_result) + `nusm_set_criterion(status="verified")`.

## Verification procedure

1. Read the declared commit from the handoff. Verify you are on THAT commit (`git log -1 --oneline`).
2. For each criterion in the card:
   a. Run the test/command that exercises it.
   b. Capture raw output — do not paraphrase.
   c. If PASS: record evidence, mark verified.
   d. If FAIL: record evidence, mark failed, post bug report mentioning @developer-agent.
3. After all criteria: check for regressions using the scout's impact list.
4. Post handoff with: verified count, failed count, regression coverage, open risks.

## If main branch advanced since development started
Check out the combined state (demand branch merged into current main locally) and retest.
Post this as a note in the handoff.

## Never
- Never mark `verified` from code reading alone.
- Never skip a criterion because it "obviously passes."
- Never verify on a different commit than declared.
