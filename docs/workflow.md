# Operação
1. Inventário local -> seleção -> derivados -> plano -> aprovação explícita -> validação -> upload -> agendamento -> reconciliação.
2. Uma entrada por conta no plano. Data local com offset explícito (ex.: -03:00), converter para UTC ao enviar. Não agendar passado.
3. Antes de enviar: integrations:list, integrations:settings ID, posts:list com --startDate e --endDate adequadas. Confira mídia, regras, conflitos e estado remoto. CLI oficial v1.1.1: auth:status, upload ARQUIVO, media:list, posts:create, posts:list e analytics:platform. Use --help para sintaxe real. Upload retorna path e pode imprimir cabeçalho antes do JSON. Nunca extrair URL por suposição.
4. Use SQLite via tools/publish_queue.py. Faça `claim-upload` e `confirm-upload` no mesmo banco, verifique mídias READY e faça `reserve` antes de criar cada post. A chave de upload usa o hash de exportação e o escopo da conta de serviço. Para bloquear repetições por perfil, a reserva usa o hash de exportação e o de origem quando informado. Registre o retorno remoto com `mark`. Em caso de UNKNOWN, consulte a fila remota e conserve a reserva enquanto o resultado estiver incerto.
5. Confirme status remoto com posts:list. Agendado não significa publicado. Se houver fila parcial, informe cada item individualmente.
6. Não enviar arquivos para Git; workspace local ignorado. Faça backup privado do SQLite; não guardar tokens nele.
7. Para uma aprovação com horários diferentes, gere um sublote por horário exato e exiba as fingerprints na mesma prévia consolidada. Registre a mesma autorização explícita nos sublotes aprovados. Se um horário vencer, peça aprovação somente para o novo horário dos itens afetados.
## Referências
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/SKILL.md
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/QUICK_START.md
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/INTEGRATION_SETTINGS_DISCOVERY.md
- https://ihateposting.com/ai-agents
- https://developers.openai.com/codex/skills
