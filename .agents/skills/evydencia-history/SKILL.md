---
name: evydencia-history
description: Auditar pastas autorizadas BAIXA/post contra histórico visual por perfil via iHatePosting, navegador autenticado e OpenCV, planejando apenas ausentes confirmados.
---
Leia `docs/month-audit.md`. Receba caminho absoluto e execute `tools/discover_sessions.py`; leia exclusivamente pastas `BAIXA\post` com mídias. Nunca peça tokens ou IDs numéricos da Meta nem procure credenciais em outros projetos; `tools/instagram_sync.py` é opcional.

Gere/atualize `workspace/state/profiles-registry.json` com `tools/visual_history.py registry --scope ESCOPO`. Realize conferência visual assistida usando o navegador já autenticado (`chrome-devtools-mcp` / `/browser`) no Meta Business Suite e nos perfis nativos, respeitando integralmente as regras de acesso das plataformas. Salve evidências locais e importe incrementalmente via `tools/history_import.py`, preservando checkpoints (`profile_checkpoints`), carrosséis internos, data real de publicação (ignorando posição de posts fixados `pinned: true`) e revisões individuais de vídeos/Reels (`video_reviews`).

Execute `tools/audit_month.py` para gerar `monthly-audit.html`, `.csv` e `.json`. A janela temporal relevante nasce da data real da sessão (`DD MM AAAA`), sendo ampliada em inconsistências. Limiares pHash/dHash/SIFT/ORB+RANSAC nunca confirmam identidade automaticamente: todo `POSSIBLE_MATCH` deve ser inspecionado visualmente e confirmado (`confirm`) ou descartado (`confirm --reject`). Um único Reel fora da janela da sessão não bloqueia sessões fotográficas posteriores.

Libere agendamentos apenas quando o destino estiver em `NOT_FOUND_RELEVANT_SCAN`. Use `session_plan.py --allow-partial-draft` somente para preparar rascunhos não agendáveis (`ready_to_schedule: false`), mantendo bloqueio no `publish_queue.py` e preservando o rascunho `5092` e o SQLite. Em ausência de prefixo `X`, escolha visualmente a melhor capa (`cover_image_id`) e mantenha o conjunto completo até `photo_max: 10` em IG/FB/TikTok.
