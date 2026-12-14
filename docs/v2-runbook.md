# Runbook V2
## Planejar
1. Autenticação CLI e/ou MCP. Descubra integrações habilitadas e settings atuais. Use CLI para mídia local. Não exponha IDs privados ou credenciais.
2. Inventário/Importação: para mídia em `workspace/inbox`, use `python tools/post.py inventory`; para pastas `BAIXA/post` enviadas pelo gestor, use `tools/import_session.py` ou `tools/session_plan.py --folders` (que já aplicam autorização permanente `consent_confirmed: true` e capa `X` sempre em primeiro lugar).
3. Consulte posts:list no período e histórico relevante; campaign_calendar.py gera apenas horários candidatos. Preencha plano com um item por perfil, formato, legenda, mídia ordenada e settings.
4. fingerprint: python tools/publish_queue.py fingerprint PLANO. Apresente digest e prévia. Após aprovação explícita, grave approved_by, approved_at (offset) e approval_digest no JSON. Um digest não autentica identidade; apenas vincula conteúdo aprovado.
## Executar
5. Revalidar esquema oficial, permissões, conflito remoto e hashes. Enviar/reusar mídia autorizada via CLI; path deve vir do retorno ou media:list, confirmar media:status quando aplicável.
6. reserve PLANO INDICE. Se houver reserva prévia ou colisão, não criar. Só após resultado positivo execute criação remota via um transporte. A reserva é durável e não expira automaticamente. Para lotes, reserve e execute um item por vez.
7. Após chamada, consulte posts:list e confronte ID, perfil, data UTC, legenda e estado; mark CHAVE QUEUE --remote-id ID (ou DRAFT/PUBLISHED/ERROR). Se retorno ambíguo, mark CHAVE UNKNOWN. Se crash antes de mark, RESERVED também é incerto. Nunca repetir automaticamente, mesmo após ERROR.
8. mark serve para registrar evidência verificada pelo operador; não consulta a API nem comprova sozinho o estado. Se nenhum resultado inequívoco, mantenha UNKNOWN e informe gestor. Não apague fila para contornar bloqueio.
## Regras oficiais
- OAuth no MCP e CLI; auth:status antes de uso.
- integrations:settings ID antes de cada agendamento; no MCP integrationSchema antes de cada chamada de scheduling. Schema é dinâmico.
- Instagram: post_type post/story, exige mídia. Story com uma imagem. Carrossel usa post; vídeo depende do formato e regras atuais. Manter `made_with_ai: false` sempre desligado (fotos nunca são de IA).
- Facebook: post/story; stories podem virar várias publicações; manter `made_with_ai: false` sempre desligado.
- TikTok: DIRECT_POST publica; UPLOAD entrega à caixa do app para finalização, não é publicação. Consulte settings por conta e não force campos não aplicáveis.
- Pinterest: board numérico descoberto, mídia obrigatória; vídeo exige capa. Validar regras atuais.
- CLI posts:create -t schedule; MCP type schedule; datas UTC. Não confundir QUEUE com PUBLISHED.
## Limites V2
Banco local SQLite não fornece idempotência do fornecedor, nem coordenação entre computadores. Reserva bloqueia a mesma mídia exata no mesmo perfil inclusive em lotes futuros; exceção exige procedimento de manutenção revisado, não remoção casual. Não há publicação automática, upload automatizado pelo Python ou reconciliação automática. A execução é pelo Codex via ferramentas oficiais.
## Fontes
https://developers.openai.com/codex/skills
https://developers.openai.com/codex/guides/agents-md
https://developers.openai.com/codex/mcp
https://ihateposting.com/ai-agents/codex
https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/SKILL.md

## Registro de upload e payload
Use claim-upload antes da chamada de upload e confirm-upload somente após resposta verificada (ID, path HTTPS, pronto). RESERVED no upload é ambíguo após falha; consulte media:list e media:status; não confie apenas no nome. O registro depende da correspondência real de hash, escopo, mídia e retorno. Não marque READY por suposição.
O comando payload gera JSON seguindo os exemplos oficiais em https://github.com/iHatePostingOrg/iHatePosting-Agent/tree/main/examples, sem chamada de rede. Só gera se o item estiver reservado, fingerprint íntegra e todas as mídias READY. Use --json após validar a conta e settings; o arquivo inclui IDs e URLs privados, portanto mantenha em workspace/state. Não reenviar o arquivo depois de uma tentativa ambígua.

O calendário aceita --accounts e --existing para descontar ocupações da consulta oficial e aplicar limite diário/intervalo mínimo. Todas as postagens retornadas, inclusive rascunhos e erros, são tratadas conservadoramente como ocupações. O filtro não consulta a API sozinho; exige snapshot recente e revisão antes da criação. A agenda de publicações não representa vagas para ensaio.

Acrescente `--integrations workspace/state/integrations.json` para usar a cadência da campanha por rede. O arquivo `--preferences`, quando existir, é um objeto indexado pelos aliases do `accounts.json`. Exemplo para um perfil com limite da conta e uma janela confirmada:

```json
{
  "estudio-instagram": {
    "max_posts_per_day": 6,
    "minimum_gap_minutes": 45,
    "windows": {
      "2026-12-14": [
        {"start": "18:00", "end": "20:00", "source": "instagram_insights"}
      ]
    }
  }
}
```

Só informe janelas com dados suficientes. Use `instagram_insights` para atividade por hora ou `post_performance` para comparação entre posts publicados. Informe `minimum_lead_minutes` quando a conta exigir antecedência. Limites do perfil reduzem o teto ou aumentam o intervalo do projeto. A saída informa `timing_source` e as opções editoriais aparecem como `editorial_candidate`.
