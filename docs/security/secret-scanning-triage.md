# Triagem de varredura de segredos (AC-12)

Procedimento do `security-agent` para varrer e triar segredos (paridade #178 e #179). A varredura nunca
imprime o valor encontrado: a saída contém apenas um trecho mascarado (`***`) e um `fingerprint`
derivado de padrão + localização.

## Varredura

    now-u-see-me secret-scan <arquivo-ou-diretório> [--json]

- Exit code `0`: nenhum segredo encontrado.
- Exit code `1`: um ou mais candidatos encontrados (saída mascarada).
- Exit code `2`: erro de uso.
- Diretórios ignorados: `.git`, `.hg`, `.svn`, `.venv`, `venv`, `node_modules`, `__pycache__`,
  `.pytest_cache`, `dist`, `build`, `.worktrees`.
- Arquivos binários (byte NUL) e arquivos maiores que 2 MiB são ignorados.
- Na biblioteca: `nowuseeme.security.scan_text(texto, caminho)` e `nowuseeme.security.scan_path(caminho)`.

## Triagem

Cada candidato vira um achado estruturado registrado pelo `security-agent` com
`nusm_add_security_finding(demand_id, kind="secret", severity, detail, actor="security-agent",
card_id=..., location=...)`. `detail` e `location` passam por `mask()` antes de gravar.

Depois, `nusm_triage_finding(finding_id, status, actor, accepted_by, note, evidence_id)`:

| Status | Significado | Obrigatório |
|---|---|---|
| `redacted` | O segredo foi removido/mascarado no código ou na configuração | — |
| `false_positive` | Não é segredo real (ex.: valor fictício de teste) | `note` recomendada |
| `resolved` | Correção comprovada | `evidence_id` de evidência da mesma demanda/card |
| `accepted` | **Aceite registrado do dono** (risco residual conhecido) | `accepted_by` (dono, ex.: `operator`) e `note`; em achados `critical`/`high`, `actor="operator"` (`operator_required`) |
| `open` | Reabre o achado | `actor` `security-agent` ou `operator` |

- Apenas `security-agent` registra achados; a triagem aceita `security-agent` ou `operator`.
- Nunca registrar o valor bruto do segredo em `detail`, `location`, `note`, documentos ou evidências;
  o serviço mascara, mas o agente não deve nem enviar o valor.
- Achados `critical`/`high` abertos bloqueiam a passagem do card de `security` para `qa`
  (`security_finding_open`), conforme `docs/security/severity-policy.md`.
- O aceite fica persistido em `security_findings` (`acceptance_by`, `acceptance_note`, `status`,
  `evidence_id`) e aparece no pacote de contexto do card.
