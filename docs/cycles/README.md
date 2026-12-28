# Histórico de ciclos (AD-16 / AC-20)

Registro persistente dos ciclos reais executados pelo Now U See Me — PRD (ou resumo, na trilha enxuta),
TRD, relatório do ciclo e decisões — como referência para contribuidores e para a autoauditoria do kit.

## O que é guardado

- Tabela `cycle_snapshots` (migração M-04): uma linha por ciclo, criada na mesma transação que marca a
  demanda como `ready_for_merge`.
  - `id`, `demand_id`, `created_at`
  - `prd_md` — último documento `prd` (ou `summary`, se a trilha for enxuta)
  - `trd_md` — último documento `trd` (nulo na trilha enxuta)
  - `report_html` — relatório do ciclo autocontido (pt-BR, sem CDN)
  - `decisions_json` — decisões registradas nos portões (gate, veredito, ator, condição, versão do documento)
- Coluna `demands.is_kit_cycle` (migração M-05): `1` quando a demanda é sobre o próprio repositório do kit
  (detectado pela presença de `src/nowuseeme/schema.sql` na raiz do projeto). A migração preenche a coluna
  para demandas já existentes.

As duas migrações são reversíveis (`DROP TABLE cycle_snapshots`, `DROP COLUMN is_kit_cycle`), fazem backup
automático antes do DDL em `Store.migrate()` e podem ser reaplicadas após restauração do backup
(`tests/test_cycles.py`).

## Comandos

Exportar os ciclos gravados para arquivos legíveis por humanos e agentes:

    nusm export-history [--demand <id>] [--json]

Gera, na raiz do projeto de cada demanda, `docs/now-u-see-me/history/<demand_id>/` com:

- `prd.md`
- `trd.md` (quando existir)
- `report.html`
- `decisions.json`

Autoauditoria — exibir apenas os ciclos do próprio kit:

    nusm report --kit-history [--json]

Sem `--kit-history`, `nusm report <demand_id>` continua exibindo o relatório de uma demanda qualquer.

## Observação

O TRD (AD-16) define o destino da exportação como `docs/now-u-see-me/history/<demand_id>/`; este diretório
`docs/cycles/` contém a documentação desta capacidade.
