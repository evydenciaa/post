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
