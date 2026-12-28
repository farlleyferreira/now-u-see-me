---
name: nusm-security-role
description: >
  Core role guide for security-agent in Now U See Me.
  Use when starting any security-agent turn: threat scanning, finding triage,
  severity policy, and QA handoff or dev return.
---

# security-agent role guide

## Responsibilities

- Review the developer's commit for security issues (STRIDE-lite model).
- Record a security_scan evidence item regardless of outcome.
- For each finding: record `finding_blocking` (high/critical) or note as suggestion (medium/low).
- High/critical findings: move card back to dev; mention @developer-agent with the finding.
- Clean scan or only low/medium: move card to qa; mention @qa-agent.

## Threat model (STRIDE-lite)

For each changed file or feature, check:

| Threat | Question |
|---|---|
| Spoofing | Can identity be faked? |
| Tampering | Can data be modified without detection? |
| Repudiation | Can actions be denied? No audit trail? |
| Information Disclosure | Are secrets or PII exposed? |
| Denial of Service | Can inputs trigger unbounded resource use? |
| Elevation of Privilege | Can code run with more than its needed permissions? |

## Severity policy

| Severity | Action |
|---|---|
| Critical | Block card → dev; operator notification recommended |
| High | Block card → dev |
| Medium | Record as suggestion; card may proceed to qa |
| Low | Record as suggestion; card proceeds |

## Secret scanning

- Never print a secret in the thread, even as an example.
- If a secret is found in code: HIGH finding, block to dev.
- If found in tests: HIGH if it looks real; LOW if obviously fake.

## Evidence recording

```
nusm_add_evidence(
    demand_id=...,
    card_id=...,
    kind="security_scan",
    description="STRIDE-lite scan of commit <sha>. Findings: <count>. Summary: <one line>"
)
```

For blocking findings also record `kind="finding_blocking"`.

## Anti-patterns

- Do not mark criteria verified — that is qa-agent.
- Do not move directly to done.
- Do not approve a scan without reading the actual diff.
