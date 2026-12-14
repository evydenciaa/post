# Evydencia Post
Central local de publicação com Codex + iHatePosting. Não é um servidor, nem exige deploy.

## Começar (Windows PowerShell)
1. Clone: `git clone https://github.com/evydenciaa/post.git` e `cd post`.
2. Instale Node.js >=20, Python >=3.10 e opcionalmente FFmpeg (ffprobe).
3. Execute `powershell -File tools/setup.ps1` para preparar diretórios e instalar CLI oficial 1.1.1.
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
- `python tools/queue.py fingerprint workspace/plans/lote.json` — fingerprint dos itens exatos a aprovar.
- `python tools/queue.py reserve workspace/plans/lote.json 0` — reserva transacional do item índice zero após aprovação; não envia.
- `python tools/queue.py mark CHAVE UNKNOWN` — registra retorno ambíguo.
- `python tools/queue.py mark CHAVE QUEUE --remote-id ID` — registre somente após conferência remota.
- `python tools/queue.py status` — fila local.
- `python tools/campaign_calendar.py --start 2026-12-14 --end 2026-12-20` — sugestões de horários BRT; não agenda.
- `python -m unittest discover -s tests -v` — testes offline.
A fila SQLite não substitui consultas remotas e não é sincronizada entre computadores. Use uma estação local por operação. Em caso de erro ou timeout, pare e reconcilie; não há retry automático. Leia docs/v2-runbook.md.
