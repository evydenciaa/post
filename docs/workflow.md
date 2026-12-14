# Operação
1. Inventário local -> seleção -> derivados -> plano -> aprovação explícita -> validação -> upload -> agendamento -> reconciliação.
2. Uma entrada por conta no plano. Data local com offset explícito (ex.: -03:00), converter para UTC ao enviar. Não agendar passado.
3. Antes de enviar: integrations:list, integrations:settings ID, posts:list com --startDate e --endDate adequadas. Confira mídia, regras, conflitos e estado remoto. CLI oficial v1.1.1: auth:status, upload ARQUIVO, media:list, posts:create, posts:list, posts:status, analytics:platform. Use --help para sintaxe real; upload retorna path e pode imprimir cabeçalho antes do JSON. Nunca extrair URL por suposição.
4. Use SQLite via tools/publish_queue.py: reserve antes de criar post, mark após conferir retorno remoto. Para uploads, use claim-upload e confirm-upload no mesmo SQLite; gere payload somente com mídia READY. Chave de mídia = SHA256 + escopo da conta de serviço; chave de publicação = hash do plano canônico (conta, mídia ordenada, legenda, horário, formato e settings). A reserva SQLite impede repetição local da chave, do slot e de mídia no mesmo perfil. Não existe garantia de idempotência remota ou sincronização entre computadores; use um único operador. Não repetir UNKNOWN nem usar outro transporte como fallback de escrita.
5. Confirme status remoto com posts:list. Agendado não significa publicado. Se houver fila parcial, informe cada item individualmente.
6. Não enviar arquivos para Git; workspace local ignorado. Faça backup privado do SQLite; não guardar tokens nele.
## Referências
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/SKILL.md
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/QUICK_START.md
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/INTEGRATION_SETTINGS_DISCOVERY.md
- https://ihateposting.com/ai-agents
- https://developers.openai.com/codex/skills
