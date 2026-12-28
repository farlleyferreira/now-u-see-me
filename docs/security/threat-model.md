# Armazenamento do modelo de ameaças (AC-12)

Modelo STRIDE-lite versionado por demanda (paridade #61, #177), persistido no banco e salvo como
documento humano em pt-BR.

## Armazenamento

- Tabela `threat_models` (migração de schema v11, reversível via backup antes do DDL):
  - `id`, `demand_id`, `version` (incrementa por demanda), `content` (JSON validado e mascarado),
    `sha256` do `content`, `author`, `created_at`;
  - restrição única `(demand_id, version)`.
- Documento `documents.kind = "threat"` (pt-BR, renderizado a partir das mesmas entradas) — exportado
  para `docs/now-u-see-me/<demanda>/threat.md` e `threat.html` pelo `nusm_export_documents`/`export`.
- O pacote de contexto expõe a versão mais recente em `project.threat_model` e a política de
  severidade em `project.security_policy`.

## Categorias STRIDE

| Categoria (`category`) | Rótulo pt-BR |
|---|---|
| `spoofing` | Falsificação de identidade |
| `tampering` | Adulteração |
| `repudiation` | Repúdio |
| `information_disclosure` | Divulgação de informação |
| `denial_of_service` | Negação de serviço |
| `elevation_of_privilege` | Elevação de privilégio |

## Ferramenta

    nusm_save_threat_model(demand_id, entries, author="security-agent")

Cada entrada (`entries` é lista não vazia de objetos):

- `category`: uma das categorias STRIDE acima (obrigatória);
- `threat`: descrição da ameaça (obrigatória);
- `mitigation`: mitigação/requisito derivado (obrigatória);
- `severity`: `critical|high|medium|low` (obrigatória);
- `boundary`: fronteira confiável afetada (opcional);
- `acceptance`: risco residual aceito (opcional; para `critical`/`high` exige `accepted_by`);
- `accepted_by`: responsável pelo aceite (obrigatório quando há `acceptance` em `critical`/`high`).

Todos os textos passam por `mask()` antes de gravar; o render também mascara por defesa em profundidade.
Na trilha reforçada, o modelo de ameaças é obrigatório (flag `requires_threat_model`).
