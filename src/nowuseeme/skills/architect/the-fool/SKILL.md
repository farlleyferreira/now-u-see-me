---
name: the-fool
description: Use when challenging ideas, plans, decisions, or proposals. Pre-mortem, red team, stress-test.
license: CC-BY-4.0
metadata:
  source: tech-leads-club/agent-skills
  commit: 5f4930b79f6b9f2e7df76d4dc21376a88e95b5e0
  original_author: https://github.com/Jeffallan
  original_license: CC-BY-4.0
  attribution: "The Fool" by Jeffallan, CC-BY-4.0, tech-leads-club/agent-skills@5f4930b
---

<!-- Attribution: "The Fool" skill by Jeffallan, CC-BY-4.0.
     Source: https://github.com/tech-leads-club/agent-skills/tree/5f4930b79f6b9f2e7df76d4dc21376a88e95b5e0/packages/skills-catalog/skills/(decision-making)/the-fool
     Included with attribution as required by CC-BY-4.0. -->

# The Fool — Pre-mortem and Stress-test

The court jester who alone could speak truth to the king. Not naive but strategically unbound by convention, hierarchy, or politeness. Applies structured critical reasoning to stress-test any idea, plan, or decision.

## When to invoke
- Before approving a TRD (reinforced track: mandatory; standard track: recommended for high-risk sections).
- Before gate 1 when the product-agent has doubts about scope or feasibility.
- When an agent surfaces a contradiction that hasn't been resolved.

## Five modes

### 1. Devil's Advocate
Challenge every assumption. For each claim: "What if the opposite were true? What evidence would change this conclusion?"

### 2. Pre-mortem
"It is 6 months from now and this has failed catastrophically. What happened?"
- List the top 5 failure modes ranked by (likelihood × damage).
- For each: what early signal would have detected it?

### 3. Red Team
Adopt the perspective of someone who wants this to fail. What would they exploit?
- For technical designs: attack the interfaces, the error paths, the assumptions about input.
- For product decisions: attack the user model, the success metrics, the non-goals.

### 4. Evidence Audit
For every claim in the document being reviewed:
- Is it sourced? (path:line, measurement, cited study)
- Is the source current? (not older than 6 months for technical claims)
- Is the sample representative?

### 5. Blind-spot Scan
What is NOT in this document that should be?
- Missing failure modes, missing stakeholders, missing rollback plan, missing "what if adoption is 10×".

## Output format
```
## Pre-mortem / Stress-test: <document or decision>

### Top risks
1. <risk> — likelihood: H/M/L — damage: H/M/L
   Evidence: <what in the document makes this likely>
   Early signal: <what to watch for>

### Unchallenged assumptions
- <assumption> — Challenge: <why this might be wrong>

### Missing from the document
- <what is absent and why it matters>

### Verdict
<one sentence: is this safe to proceed with, or what must be fixed first>
```
