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
- Preservar originais e rostos; publicar apenas fotos/pastas enviadas pelo gestor (que já possuem autorização permanente dos responsáveis) e nunca publicar dados pessoais. Rótulo de IA (`made_with_ai`) deve permanecer sempre desligado (`false`).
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
- Quando o gestor indicar uma ou mais pastas `BAIXA/post`, use `tools/import_session.py --folder` (ou `tools/session_plan.py --folders` para sequências) com caminho exato entre aspas. Nunca percorra pastas não solicitadas. Leia `docs/photo-sessions.md` e skill `evydencia-media`.
- Trate cada pasta `post` como uma sessão separada; nunca misture famílias. Quando houver arquivo com prefixo `X`/`x`, ele é ordenado primeiro (`F01 [X]`) e vai sempre como capa (`media[0]`) em todos os perfis; não exponha nomes originais, caminhos com nome ou telefone.
- Padrão auditado: JPEG sRGB horizontal 2500x1786. Preserve proporção e marca d'água; não impor 4:5. Legenda depende de análise visual de Natal/Ano Novo, não nome da pasta.
- Pastas e fotos enviadas pelo gestor já entram com `consent_confirmed: true` por autorização permanente do responsável; use `source_sha256` e `queue.sqlite3` para bloquear duplicidades de variantes por perfil.

## V5 — volume, sessões e formatos
Leia docs/operations-v5.md. Agende o quanto antes dentro de janelas adequadas; todos os perfis habilitados participam, mas cada pasta gera no máximo uma publicação por perfil (foto/carrossel OU vídeo). Não repetir a pasta usando outra seleção. Preserve planos existentes; status ALREADY_PLANNED não autoriza novo envio. Backlog indica destinos ainda pendentes, não sucesso. Use apenas legendas finalizadas; TODO bloqueia. Para vídeo real MP4 da pasta indicada, analise a duração, frames, áudio e contexto; não transformar fotos em vídeo automaticamente. X é capa do carrossel ou Pin de foto, e capa adicional no Pinterest vídeo; outros vídeos precisam de capa própria conforme schema. Confirme autorização, disponibilidade, limites reais e rotulagem obrigatória antes de upload. TikTok comercial próprio exige brand_organic_toggle=true.

## V6 — auditoria de mês antes de postar
O gestor confirma que BAIXA/post criado manualmente com mídia é autorização de divulgação. Somente ler essa pasta; não ler fotos soltas, TRATADAS, RAW, etc. Quando receber mês/dia/sessão, leia docs/month-audit.md e skill evydencia-history. Primeiro sincronize histórico real por conta, depois audit_month.py, depois session_plan.py --root. Uma foto inequivocamente igual em qualquer posição do carrossel bloqueia a sessão inteira só naquela conta. Candidatos perceptuais exigem revisão; histórico incompleto não autoriza concluir ausência. Preserve o SQLite e consulte iHatePosting para agenda/erros. Não realizar novos envios enquanto houver dúvida no perfil. Nunca use tokens de outra conta sem autorização, nem exponha dados privados.

## V6.1 — conferência visual assistida sem API Meta
Operar com 3 fontes autorizadas: (A) `ihateposting` CLI/MCP oficial, (B) navegador autenticado (`chrome-devtools-mcp` / `/browser`) no Meta Business Suite e nos perfis nativos respeitando regras de acesso (sem extração de cookies, endpoints privados ou contorno de bloqueios), e (C) `tools/visual_match.py` + `tools/visual_history.py` (`SHA256`, `pixel_sha256`, `pHash`, `dHash`, `OpenCV SIFT/ORB + RANSAC`). Não exigir tokens, apps de desenvolvedor ou IDs numéricos da Meta (`instagram_sync.py` é opcional). Cadastre os 13 perfis em `workspace/state/profiles-registry.json`. Use a data real da sessão (`DD MM AAAA`) para janela temporal pertinente (ampliando se desconhecida/inconsistente), data real de publicação ignorando ordem de posts fixados, cobertura individual de vídeos/Reels (`video_reviews`), checkpoints incrementais (`profile_checkpoints`) e os 8 estados (`PUBLISHED_MATCHED`, `SCHEDULED`, `DRAFT_PLAN`, `NOT_FOUND_RELEVANT_SCAN`, `NOT_FOUND_PARTIAL_SCAN`, `POSSIBLE_MATCH`, `AUDIT_INCOMPLETE`, `ERROR`). Carrosséis podem usar até `photo_max: 10` em Instagram/Facebook/TikTok, escolhendo a melhor capa visual quando não houver prefixo `X`. Permitir rascunho em casos parciais apenas com `--allow-partial-draft` (`ready_to_schedule: false`), bloqueando agendamento até `NOT_FOUND_RELEVANT_SCAN`. Gere `monthly-audit.html/.csv/.json` e preserve rascunhos existentes (ex. `5092`).