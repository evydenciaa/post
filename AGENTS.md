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

## V3 — distribuição e regras de formato
- Natal: TODOS os perfis habilitados retornados pela descoberta atual participam. Não restringir a perfis prioritários. Perfil desconectado, incompatibilidade ou ausência de mídia autorizada: registrar bloqueio, nunca omitir silenciosamente.
- Use skill evydencia-platforms antes de escrever legendas ou escolher formatos. Leia config/platforms.json e docs/platforms.md. Gere uma legenda por perfil, respeitando objetivo, audiência e contagem UTF-16. Não preencher até o limite máximo nem truncar automaticamente.
- Inclua platform em cada item do plano. Rode python tools/platform_rules.py lint PLANO antes da aprovação, e python tools/platform_rules.py coverage PLANO SNAPSHOT para conferir todos os canais habilitados. O validador de publicação também aplica as regras locais. Consulte schema/integração de cada conta antes da criação; o menor limite aplicável prevalece.

## V4 — fluxo real de fotos
- Quando o gestor indicar uma pasta BAIXA/post, use tools/import_session.py --folder com caminho exato entre aspas. Nunca percorra outras sessões sem solicitação. Leia docs/photo-sessions.md e skill evydencia-media.
- Trate uma pasta post como uma sessão; não misture famílias, não interpretar prefixos de nomes como ordem. Use manifest atual e contact sheet local; não exponha caminhos com nome/telefone.
- Padrão auditado: JPEG sRGB horizontal 2500x1786. Preserve proporção e marca d'água; não impor 4:5. Legenda depende de análise visual de Natal/Ano Novo, não nome da pasta.
- A seleção em post não é autorização de divulgação. Confirme antes de upload; use source_sha256 para revisão de duplicidades de variantes.
