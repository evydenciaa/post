# Evydencia Post
Central local de publicação com Codex + iHatePosting. Não é um servidor, nem exige deploy.

## Começar (Windows PowerShell)
1. Clone: `git clone https://github.com/evydenciaa/post.git` e `cd post`.
2. Instale Node.js >=20, Python >=3.10 e opcionalmente FFmpeg (ffprobe).
3. Se usar um ambiente virtual, crie-o dentro de `workspace`, por exemplo `py -3.12 -m venv workspace/.venv`, e ative-o. Execute `powershell -File tools/setup.ps1` para preparar diretórios e instalar CLI oficial 1.1.1.
4. Execute `ihateposting auth:login` e `codex mcp add ihateposting --url https://app.ihateposting.com/mcp/oauth`, depois `codex mcp login ihateposting` se necessário.
5. Instale skill oficial: `npx skills add iHatePostingOrg/iHatePosting-Agent` (selecione Codex).
6. Abra Codex na raiz. Peça: "Audite as integrações e prepare meu calendário, sem publicar".
7. Coloque mídias autorizadas em workspace/inbox. Execute `python tools/post.py inventory` para inventário local.

## Comandos locais
- python tools/post.py doctor — checa executáveis, sem autenticar
- python tools/post.py init — cria pastas locais
- python tools/post.py inventory — SHA256, tamanho, tipo e metadados ffprobe quando disponível
- python tools/post.py validate workspace/plans/lote.json — valida plano, arquivos, hashes, horário e aprovação registrada; não publica
- ihateposting auth:status / integrations:list / integrations:settings ID / posts:list — consultas oficiais

Leia AGENTS.md, docs/workflow.md e templates/plan.example.json.
**Repositório público:** nunca versionar mídias de clientes, legendas privadas, IDs de contas, logs, tokens ou workspace. Git não é armazenamento de fotos. Aprovação explícita por lote é necessária antes de upload ou postagem. O iHatePosting executa a fila remota; nenhum cron de publicação neste projeto.

## V2 — calendário e fila persistente
- `python tools/publish_queue.py fingerprint workspace/plans/lote.json` — fingerprint dos itens exatos a aprovar.
- `python tools/publish_queue.py reserve workspace/plans/lote.json 0` — reserva transacional do item índice zero após aprovação; não envia.
- `python tools/publish_queue.py mark CHAVE UNKNOWN` — registra retorno ambíguo.
- `python tools/publish_queue.py mark CHAVE QUEUE --remote-id ID` — registre somente após conferência remota.
- `python tools/publish_queue.py status` — fila local.
- `python tools/campaign_calendar.py --start 2026-12-14 --end 2026-12-20` — sugestões de horários BRT; não agenda.
- `python -m unittest discover -s tests -v` — testes offline.
A fila SQLite não substitui consultas remotas e não é sincronizada entre computadores. Use uma estação local por operação. Em caso de erro ou timeout, pare e reconcilie; não há retry automático. Leia docs/v2-runbook.md.

### Upload e payload com trilha local
Preencha workspace_scope com alias local estável da conta iHatePosting autenticada (não o perfil social). A fingerprint V2 inclui esse escopo.
- `python tools/publish_queue.py claim-upload PLANO 0 0` — reserva a mídia; se READY, devolve ID e path reutilizáveis.
- Após upload oficial e verificação de prontidão: `python tools/publish_queue.py confirm-upload ESCOPO SHA256 MEDIA_ID PATH`.
- Depois de reserve: `python tools/publish_queue.py payload PLANO 0 --output workspace/state/item-0.json` — monta JSON oficial para `ihateposting posts:create --json workspace/state/item-0.json`. Este último é uma operação real: execute somente com aprovação e verificação prévia das regras remotas, uma única vez. 
- A reserva não é um token de uso único remoto; o operador precisa respeitá-la. Não reutilize payload após a primeira tentativa.

Para filtrar horários por perfil, exporte o JSON normalizado da consulta oficial de posts (objeto {"posts":[...]}, com integrationId, publishDate e state) em workspace/state/existing.json. Crie accounts.json com mapa de aliases para IDs autorizados. Execute campaign_calendar.py --start 2026-12-14 --end 2026-12-20 --accounts workspace/state/accounts.json --existing workspace/state/existing.json. O snapshot deve ser recente e cobrir a janela e margens do intervalo mínimo; confira novamente antes de agendar. Não representa disponibilidade de ensaios.

Para a cadência por rede e o escalonamento de perfis, acrescente `--integrations workspace/state/integrations.json`. Entre 14 e 20/12, o Instagram tem teto de 10 posts por dia por perfil e intervalo mínimo de 30 minutos. As outras redes mantêm dois posts por dia e quatro horas de intervalo. Quando houver dados por hora ou limites mais restritivos para um perfil, acrescente `--preferences workspace/state/calendar-preferences.json` seguindo [o runbook](docs/v2-runbook.md). Todos os horários são candidatos até a revisão e aprovação.

## V3 — todos os perfis e adaptação por rede
- Leia docs/platforms.md e a skill evydencia-platforms.
- Inclua platform em cada item e escreva uma legenda específica por perfil. Limites operacionais: Instagram 2200; Facebook 63206; TikTok 2000/título 90; Pinterest 500/título 100. Contagem UTF-16 conservadora.
- `python tools/platform_rules.py lint workspace/plans/lote.json` — valida legenda, título, formato e mídia antes da aprovação.
- `python tools/platform_rules.py coverage workspace/plans/campanha.json workspace/state/integrations.json` — verifica cobertura de todos os habilitados e plataforma correspondente.
- Acrescente `--schemas workspace/state/platform-schemas.json` aos dois comandos para aplicar os menores limites de legenda e título. Use um objeto por plataforma com o retorno atual de `integrationSchema`. Confira também `integrations:settings` por perfil antes de agendar.
- Snapshot real de integrações fica local. O lint não substitui schemas vivos nem aprovação. Todas as contas participam, sem selecionar apenas as prioritárias. O agendamento continua condicionado à autorização do lote.

Exemplos de legendas específicas: templates/captions.natal.example.json. A cobertura considera somente itens que passam o lint local.

## V4 — receber uma pasta pronta do estúdio
Instale dependências de imagens: `python -m pip install -r requirements.txt`.
`python tools/import_session.py --folder "L:\\NATAL\\<mes>\\<dia>\\<sessao>\\BAIXA\\post"`
O comando prepara manifest, cópias JPEG e prancha local. Imagens já adequadas preservam os bytes originais, enquanto as demais recebem um derivado sem metadados privados. Arquivos iniciados por `X`/`x` são ordenados em primeiro lugar (`F01 [X]`) para irem sempre como capa em todos os perfis, e pastas enviadas pelo gestor já entram com `consent_confirmed: true` por autorização permanente dos responsáveis (`made_with_ai: false` sempre desligado). Para processar uma sequência de pastas como sessões separadas, use `python tools/session_plan.py --folders "PASTA1" "PASTA2" --start 2026-12-14 --end 2026-12-20`. Leia docs/photo-sessions.md.

## V5 — operação intensiva de Natal
Leia docs/operations-v5.md. O calendário usa janelas amplas e prioridade por dia, com metas por perfil (IG 10, FB 6, TT 4, Pinterest 5; não são limites oficiais). Planos anteriores ocupam horários; não são sobrescritos. session_plan.py devolve ALREADY_PLANNED, DUPLICATE_INPUT, IMPORT_BLOCKED ou BACKLOG quando aplicável. Se faltarem legendas, o plano fica para revisão; não aprovar TODO. Edite apenas rascunhos não aprovados, revalide e gere nova fingerprint. Para vídeo, o importador aceita MP4 H.264/AAC e usa FFmpeg/FFprobe; informe format=video e video_id no JSON editorial por perfil, quando apropriado. Não misture foto e vídeo no carrossel local. Não enviar antes da aprovação.

## V6 — auditoria por mês
python tools/discover_sessions.py --root "L:\NATAL\DEZEMBRO"
Depois sincronize histórico por conta com instagram_sync.py, conforme docs/month-audit.md, e execute audit_month.py. session_plan.py --root exige auditoria visual completa por destino. Fotos e dados de clientes permanecem em workspace ignorado pelo Git. Não há autenticação automática da Meta nem integração histórica completa de TikTok/Facebook/Pinterest nesta versão.
V6: o planejamento CLI de pastas explícitas também exige auditoria visual. Para histórico das demais plataformas, consulte history_import.py e templates/history-import.example.json. Não confundir importação parcial com ausência confirmada.

## V6.1 — conferência visual assistida (navegador + OpenCV)
- Sem API Meta obrigatória: tokens/IDs da Meta não são pré-requisito (`instagram_sync.py` é opcional). Instale `opencv-python-headless` via `requirements.txt`.
- Cadastro dos 13 perfis: `python tools/visual_history.py registry --scope ESCOPO` grava `workspace/state/profiles-registry.json`.
- Conferência visual via navegador autenticado (`chrome-devtools-mcp` / `/browser` no Meta Business Suite e perfis nativos) + ingestão incremental por `tools/history_import.py` (com suporte a posts fixados e revisões individuais em `video_reviews`).
- Motor multicamadas em `tools/visual_match.py` (`SHA256`, `pixel_sha256`, `pHash`, `dHash`, `OpenCV SIFT/ORB + RANSAC` + NCC); candidatos duvidosos viram `POSSIBLE_MATCH` até revisão humana (`confirm` ou `--reject`).
- Relatório local em `workspace/reports/monthly-audit.html` (com miniaturas e filtros), `.csv` e `.json` nos 8 estados V6.1 (`PUBLISHED_MATCHED`, `SCHEDULED`, `DRAFT_PLAN`, `NOT_FOUND_RELEVANT_SCAN`, `NOT_FOUND_PARTIAL_SCAN`, `POSSIBLE_MATCH`, `AUDIT_INCOMPLETE`, `ERROR`).
- Carrosséis até 10 fotos (`config/platforms.json`); `--allow-partial-draft` permite rascunho não agendável (`ready_to_schedule: false`) preservando `5092` e bloqueando envio sem `NOT_FOUND_RELEVANT_SCAN`.
