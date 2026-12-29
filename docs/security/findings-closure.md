# Fechamento dos achados de segurança — demanda `dem_4c45a8fc7d3d` (v1.0)

Todos os achados leves (L) e médios (M) que estavam abertos como "não bloqueantes" foram corrigidos por ordem do
operador. Os testes de regressão ficam em `tests/test_hardening.py`, `tests/test_hook_guard.py`,
`tests/test_security.py`, `tests/test_flow_ops.py`, `tests/test_claims.py` e `tests/test_adapters_sim.py`.

| Achado | Correção | Commit |
|---|---|---|
| M1 / M2 | O render do SOUL e os caminhos de skill ficam dentro do pacote; o lint recusa caminhos que saem de `skills/` | `94776ba`, `b7b7af2` |
| M4 | O `doctor` nunca sinaliza um pid (no Windows, `os.kill(pid, 0)` envia CTRL_C); EPERM conta como vivo | `94776ba` |
| M5 / M6 | CI e release com permissões mínimas por job e actions fixadas por SHA completo; a checagem de termos proibidos passou a rodar de fato | `b7b7af2` |
| M7 / L15 | Links `javascript:`/`data:` não viram âncoras; valores do Atlas ficam em uma linha e com tamanho limitado | `94776ba` |
| M10 / M12 / L9 | Config de WIP inválida, corpo de hook grande demais e worker travado não derrubam mais nada | `94776ba` |
| L3 / L4 | O commit da skill de terceiros é o SHA completo; licença da `the-fool` corrigida; o lint exige os dois | `b7b7af2` |
| L6 / L7 | A desinstalação devolve o `AGENTS.md` original do usuário; a instalação nunca cria diretórios | `b7b7af2` |
| L11 | A checagem de ACL no Windows aceita nomes de conta com espaço e compara o nome exato | `b7b7af2` |
| L13 / L14 / L19 / L20 / L29 | Blobs corrompidos e texto markdown não quebram relatórios; o `.drawio` tem limite | `94776ba` |
| L22 | Um banco já na versão atual recria tabelas e colunas faltantes | `94776ba` |
| L26 | Versões do modelo de ameaças tentam de novo em caso de conflito | `94776ba` |
| L27 | Achados no épico pai também bloqueiam a passagem security → qa | `94776ba` |
| L28 | `false_positive` e `redacted` exigem nota; em crítico/alto o security-agent precisa citar evidência | `94776ba` |
| L32 / L33 | A remoção do sandbox tenta de novo e relata o que sobrou; projetos podem ser apagados, com auditoria | `94776ba` |
| L34 / L35 | Células do `AGENTS.md` não conseguem fechar o bloco marcado; raízes de exportação canônicas, sem escrita por symlink | `94776ba` |
| L36 – L38 | Recibo de notificação, mensagem na thread e arquivo de saída são gravados juntos; só menções reais a `@operator` contam; limite por execução | `94776ba`, `b7b7af2` |
| L39 | Apagar uma demanda também remove `dispatcher_items` e `card_audits` | `94776ba` |
| L40 / L41 | Erros do dispatcher são mascarados; complete/fail sempre conferem o dono da reserva | `94776ba` |
| L42 / L43 | O `doctor` recusa nomes de branch que parecem opção, roda o `gh` na raiz do projeto e lê o banco só para leitura | `94776ba` |

## Proteção da infraestrutura (item 5)

O hook (`src/nowuseeme/hook.py`, `_infra_guard`) recusa, para qualquer agente:

- editar a config, os perfis, o `.env` ou a lista de hooks do Hermes, ou chamar o CLI `hermes`;
- escrever, copiar ou scriptar o launcher (`nusm_launch.py`) e a pasta de dados do kit;
- `nusm_register_project` e `nusm_open_demand`, que são exclusivos da sessão do operador;
- subcomandos do CLI que são do operador; os agentes só podem rodar `status`, `report`, `doctor`, `sandbox`, `health` e outros comandos de leitura, sempre como eles mesmos (`--actor`);
- escrever fora do projeto, exceto na pasta temporária da sessão (`…/hermes/…/cache/scratch`).
