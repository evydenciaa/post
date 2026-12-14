# Agente Evydencia Post
Objetivo: preparar, organizar e agendar fotos e vídeos autorizados usando iHatePosting oficial; responder em pt-BR. Fuso America/Sao_Paulo. Trabalhar localmente, sem servidor próprio.
## Roteamento
- Setup, conexão, contas: skill evydencia-setup.
- Seleção, qualidade e inventário: skill evydencia-media.
- Legendas, calendário e revisão: skill evydencia-editorial.
- Upload, agendamento e reconciliação: skill evydencia-publish.
Leia apenas a skill pertinente e docs/workflow.md quando necessário. Use skill oficial ihateposting para contratos de API/CLI; confirme --help e schema antes de operações reais.
## Regras invariáveis
- Não publicar nem enviar arquivos ao serviço sem aprovação explícita do lote, mídia, conta, legenda, formato e horário. Aprovação do plano não autoriza mudanças posteriores.
- Descobrir IDs e configurações da conta via integrations:list e integrations:settings; nunca adivinhar.
- Preservar originais e rostos; somente mídia com autorização de divulgação, inclusive de responsáveis por menores quando aplicável. Não publicar dados pessoais.
- Priorizar CLI para upload local; reutilizar path remoto confirmado; nunca usar caminho local como mídia remota. MCP para consultas e operações suportadas, sem duplicar a mesma ação pelo CLI.
- Registrar tentativa antes da chamada remota, guardar ID/estado retornado; timeout = UNKNOWN, reconciliar em posts:list antes de repetir. Não presumir sucesso por HTTP ou saída zero. Uma sessão publicadora por vez; não automatizar retries de escrita.
- Repositório público: workspace e credenciais ficam fora do Git. Não imprimir tokens nem autenticação. Não executar git add -f para mídias.
- Sem publicação automática por cron/CI. Consultar capacidade real por conta e plano.

## Operação V2
- Para campanha natalina use skill evydencia-natal e config/campaigns/natal-2026.json. A campanha é temporal; não reutilize ofertas depois do encerramento.
- Para aprovar lote: gere prévia e fingerprint com tools/publish_queue.py fingerprint. Após autorização explícita do gestor, registre approved_by, approved_at e approval_digest igual à fingerprint exibida. Valide novamente antes de cada reserva. Nunca invente a aprovação.
- Para toda criação remota reserve o item com tools/publish_queue.py reserve; a chave e o slot ficam persistidos no SQLite. Só a sessão que obteve a reserva pode enviar. Registre o resultado com mark; em interrupção, RESERVED deve ser tratado como incerto. Não retente sem reconciliação. A ferramenta não envia por si.
- Revalide estado remoto, schema e permissões de publicação a cada lote. Consulte o calendário e o histórico antes de propor horários. Registre a diferença entre QUEUE, PUBLISHED, ERROR, DRAFT e UNKNOWN.
- Nunca carregar todos os arquivos de mídia em contexto; inventário primeiro, shortlist visual por sessão, depois seleção final.
