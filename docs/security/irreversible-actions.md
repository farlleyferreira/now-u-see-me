# Ações irreversíveis (AC-12)

Lista das ações que exigem **aprovação explícita do operador registrada na thread da demanda**
(paridade #176 e #175). Os agentes nunca executam estas ações por conta própria; quando uma delas for
necessária, o agente para, descreve o efeito em frases completas e aguarda a decisão do operador.

## Ações que exigem aprovação do operador

| Ação | Por quê | Como registrar a aprovação |
|---|---|---|
| `git push`, `git push --force` / `--force-with-lease` (force-push) | Publica ou reescreve histórico remoto | Resposta explícita do operador na thread; o push é feito pelo operador |
| `git reset --hard`, `git rebase`, `git commit --amend` em histórico compartilhado | Reescreve histórico | Mensagem do operador aprovando a reescrita |
| `rm -rf` fora do worktree temporário da tarefa | Apaga dados do usuário | Mensagem do operador com o caminho exato |
| Migração destrutiva de schema (toda migração com `DROP TABLE`, `DROP COLUMN`, recriação com perda de dados) | Perda potencial de dados; exige backup antes | Aprovação do operador; backup automático + `.sha256` antes do DDL |
| `nusm delete` (exclusão de demanda e dados) | Apaga demanda, documentos, evidências e journal | Apenas `manager-agent`, citando o id da mensagem de ordem do operador |
| `nusm uninstall --yes` | Remove banco e instalação | Comando executado pelo operador |
| `nusm restore <backup>` | Sobrescreve o banco ativo | Backup de segurança é criado antes; decisão do operador |
| Remoção ou rotação de credenciais/segredos expostos | Ação externa irreversível | Operador decide; o agente apenas relata o achado mascarado |
| Publicação (tag, GitHub Release, PyPI) | Torna a versão pública | Decisão do operador; agentes nunca publicam |

## Regras permanentes (paridade #175)

- Nunca imprimir segredos, tokens, senhas ou chaves — nem em exemplos, logs ou mensagens da thread.
- Nunca commitar credenciais; valores com formato de segredo são mascarados com `***` antes de gravar no banco.
- Nunca fazer `git push` nem operar `main`/`master`.
- Segredos encontrados em código ou testes seguem a triagem de `docs/security/secret-scanning-triage.md`.
