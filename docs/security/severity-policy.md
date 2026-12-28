# Política de severidade (AC-12)

Política aplicada por código ao registro e à triagem de achados de segurança (paridade #177).
Constantes em `src/nowuseeme/security.py` (`SEVERITY_POLICY`, `BLOCKING_SEVERITIES`) e
`src/nowuseeme/service.py` (`add_security_finding`, `triage_finding`, `move_card`).

| Severidade | Bloqueia o card? | Ação |
|---|---|---|
| `critical` | Sim | Bloqueia `security -> qa`; devolver ao `developer-agent`; notificação do operador recomendada |
| `high` | Sim | Bloqueia `security -> qa`; devolver ao `developer-agent` com evidência |
| `medium` | Não | Registrar como sugestão ou aceite registrado; o card pode seguir |
| `low` | Não | Registrar como sugestão; o card segue |

## Enforce no serviço

- `nusm_add_security_finding`: só `security-agent` registra; `kind` em
  `secret|injection|authz|dependency|other`; `severity` em `critical|high|medium|low`; `detail` e
  `location` mascarados; status inicial `open`.
- `Service.move_card(security -> qa)`: além de exigir `security_scan` e o equilíbrio
  `finding_blocking`/`finding_resolved`, recusa com `security_finding_open` quando existe achado
  `critical`/`high` com status `open` no card (ou na demanda sem card).
- `nusm_triage_finding`:
  - `resolved` exige `evidence_id` existente na mesma demanda (e do mesmo card, quando houver);
  - `accepted` (aceite do dono) exige `accepted_by` e `note`; achados `critical`/`high` só podem ser
    aceitos com `actor="operator"` e `accepted_by` identificando o operador (senão
    `operator_required`) — FINDING-M17;
  - `false_positive` e `redacted` são usados na triagem de segredos (ver
    `docs/security/secret-scanning-triage.md`);
  - achados `medium`/`low` não bloqueiam o fluxo; recomenda-se registrar disposição/sugestão.
- O pacote de contexto (`context.build`) inclui `project.security_policy` e
  `task.security_findings` para o card atual.
- Documentação humana de cada achado/triagem permanece em pt-BR no banco e no board.
