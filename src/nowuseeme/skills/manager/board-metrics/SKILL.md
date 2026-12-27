---
name: board-metrics
description: Use when producing cycle report or answering operator questions about team health. Numbers from database only.
---

# Board Metrics

## Principle: numbers 100% from the database, zero LLM estimation
Every metric is calculated from `nusm_report`. If a metric cannot be calculated, report `—` and name what instrumentation is missing.

## Key metrics

### Flow
- **Cycle time per task**: creation → done. Report p50/p80/p90/p95.
- **Wait time at human gates**: gate opened → operator decision. Exclude auto-unblocks.
- **Dev↔QA loops**: times a card moved back from qa to dev.
- **Security returns**: times a card moved back from security to dev.

### Quality
- **First-pass yield (FPY)**: tasks passing QA on first attempt / total tasks.
- **Defect rate**: bugs found in QA / acceptance criteria verified.

### Efficiency
- **WIP**: cards in running state per phase.
- **Tokens per agent**: from `runs` table, grouped by agent.
- **Cost (estimated)**: tokens × price from local price table — always marked as estimated.

### Autonomy
- **Operator interventions**: messages of kind `intervention`.
- **Human response time**: time from agent question to operator reply.
- **Proxy decisions**: decisions with `by_proxy=1` / total decisions.

## Aggregation
- Aggregate = sum of numerators / sum of denominators. Never average of averages.
- Exclude demands marked as test from all metrics.
- Cancelled demands: include in cycle time and autonomy, exclude from quality metrics.

## Report structure
1. Numbers table (no prose mixed into numbers).
2. Manager analysis (prose, cites numbers, explains causes).
3. Proposals (evidence + expected effect + cost of being wrong; none applied without approval).
4. Methodology and limitations.
