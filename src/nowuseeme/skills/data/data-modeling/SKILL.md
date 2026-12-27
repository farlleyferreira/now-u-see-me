---
name: data-modeling
description: Use when designing database schemas, migrations, queries, or data pipelines. Invoked by architect-agent.
---

# Data Modeling

## Responsibilities of the data-agent
- Schema design: tables, indexes, constraints, normalization trade-offs.
- Query optimization: explain plans, index strategy, pagination.
- Migrations: forward-only, idempotent, with rollback documented.
- Storage trade-offs: SQLite vs PostgreSQL vs key-value vs time-series.
- Data pipelines: ingest, transform, load; failure modes; idempotency.

## Invocation
Called by `@architect-agent` or any other agent when the demand involves:
- New tables or schema changes.
- Data migration (forward or backward).
- Query performance concerns.
- PII or sensitive data handling.

## Output
- Schema definition (SQL) with column justifications.
- Migration script (idempotent, forward-only).
- Rollback procedure (documented even if not scripted).
- Trade-off analysis: at least two alternatives with pros/cons.
- All claims cite path:line in the existing schema.

## Rules
- Never design a schema without reading the existing one first.
- PII columns: flag explicitly; check if the demand requires encryption or masking.
- Migrations that DROP or ALTER existing columns: flag as high risk; require reinforced track minimum.
