# Auditoria V6.1 — Conferência Visual Assistida sem API Meta

Entrada absoluta, ex. `L:\NATAL\DEZEMBRO`, `L:\NATAL\DEZEMBRO\11 12 2026` ou pasta de uma sessão. Estrutura fixa `MÊS > DD MM AAAA > SESSÃO > BAIXA > post`. A presença da pasta `post` com mídias elegíveis é autorização de divulgação permanente. Ausente ou vazia: ignorar. Não seguir symlinks/junctions e nunca ler `RAW`, `TRATADAS`, `MUSICA`, `STICKER` ou arquivos soltos.

## Arquitetura de 3 Fontes

1. **`ihateposting` oficial (CLI/MCP):** lista oficial dos 13 perfis habilitados, agendamentos, rascunhos, erros e publicações disponíveis (`integrations:list`, `integrations:settings`, `posts:list`).
2. **Navegador autenticado (`chrome-devtools-mcp` / `/browser`):** inspeção assistida no **Meta Business Suite** (`https://business.facebook.com/latest/`) e nos perfis nativos (incluindo `@estudioevydenciaa`, `@fotosdenataltijucas` e expansão gradual), respeitando as regras das plataformas — sem scraping não autorizado, extração de cookies, endpoints privados ou contorno de bloqueios.
3. **Motor visual e memória local (`Python`, `Pillow`, `OpenCV`, `SQLite`):** deduplicação em camadas em `tools/visual_match.py` (`SHA256`, `pixel_sha256`, `pHash`, `dHash`, `SIFT/ORB + RANSAC` com verificação geométrica e NCC) e persistência incremental em `workspace/state/visual-index.sqlite3`.

> `tools/instagram_sync.py` permanece apenas como módulo opcional. Nenhuma operação exige token ou ID numérico da Meta.

## Fluxo Operacional

1. **Cadastro de perfis e descoberta:**
   - `python tools/visual_history.py registry --scope ESCOPO` gera `workspace/state/profiles-registry.json` com os 13 perfis, URLs, método de auditoria, última revisão e estado de acesso.
   - `python tools/discover_sessions.py --root "L:\NATAL\DEZEMBRO"` aponta dias encontrados, pastas com e sem `BAIXA\post`, vazias, total de fotos/vídeos e eventuais problemas.
2. **Ingestão assistida de histórico e checkpoints (`history_import.py`):**
   - Capturas autorizadas em `workspace/cache/browser-audit/` + JSON normalizado (`templates/history-import.example.json`) registram posts observados (`pinned`, `format`, `published` real), imagens de carrossel, revisões individuais de vídeo/Reel (`video_reviews`) e checkpoint incremental (`COMPLETE`, `PARTIAL` ou `INTERRUPTED`).
   - Janela temporal pertinente usa a data real da sessão (`DD MM AAAA`), ampliando automaticamente quando desconhecida ou com anomalia temporal (`temporal_anomaly`). Posts fixados antigos (`pinned: true`) mantêm a data real e não distorcem o intervalo.
3. **Auditoria visual e matriz HTML/CSV/JSON (`audit_month.py`):**
   - `python tools/audit_month.py --root "L:\NATAL\DEZEMBRO" --scope ESCOPO`
   - Produz `workspace/reports/monthly-audit.json`, `monthly-audit.csv` e `monthly-audit.html` (miniaturas locais, filtros por data, rede, perfil e situação, links de evidência).
   - **8 estados oficiais:** `PUBLISHED_MATCHED`, `SCHEDULED`, `DRAFT_PLAN`, `NOT_FOUND_RELEVANT_SCAN`, `NOT_FOUND_PARTIAL_SCAN`, `POSSIBLE_MATCH`, `AUDIT_INCOMPLETE`, `ERROR`.
   - Qualquer candidato `POSSIBLE_MATCH` (`PERCEPTUAL` ou `GEOMETRIC_SIFT/ORB`) exige inspeção visual lado a lado; limiares numéricos não são prova definitiva. Confirme com `visual_history.py confirm` ou descarte falso positivo com `--reject`.
4. **Planejamento seguro (`session_plan.py`):**
   - Carrosséis aceitam até `photo_max: 10` em Instagram, Facebook e TikTok (`config/platforms.json`). Quando não houver prefixo `X`, escolha visualmente a melhor capa (`cover_image_id` em `captions.json`).
   - Destinos liberados para agendamento apenas em `NOT_FOUND_RELEVANT_SCAN`. O parâmetro `--allow-partial-draft` gera apenas rascunhos marcados `ready_to_schedule: false`, bloqueados em `post.py validate` e `publish_queue.py`.
   - Rascunhos anteriores (ex.: sessão `5092`) e SQLite são preservados integralmente sem duplicidades.
