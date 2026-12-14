---
name: evydencia-natal
description: Planejar a campanha de fotos de Natal do Estúdio Evydência, selecionar famílias e carrosséis, distribuir conteúdo por perfil e agendar lotes aprovados.
---
Leia config/campaigns/natal-2026.json, config/brand.md e docs/natal-editorial.md. Confirme a temporada e condições comerciais; datas e percentuais são propostas, não métricas. Faça inventário e shortlist visual; não classifique rostos automaticamente nem identifique crianças pelo nome. Agrupe por sessão/pasta e contexto autorizado; fotos horizontais são bem-vindas. Selecione capa forte, variedade e sequência emocional. Priorize Instagram feed, mas distribua para todos os perfis habilitados; adapte narrativa a cada público e formato. Consulte calendário remoto antes de escolher horários; derive hipóteses de desempenho de métricas reais quando disponíveis. Mostre tabela por dia, perfil, formato, fotos e legenda; peça aprovação do lote com fingerprint. Execute evydencia-publish somente após autorização.

Para a campanha de 14 a 20/12/2026, execute campaign_calendar.py com --accounts, --existing e --integrations, usando snapshots recentes no workspace. Inclua --preferences com janelas verificadas e limites específicos quando disponíveis, conforme docs/v2-runbook.md. Use o teto por rede como capacidade e programe o primeiro horário viável após aprovação. Informe fotos e perfis sem encaixe na prévia consolidada.

Use evydencia-platforms para legendas e formatos, verifique coverage com snapshot atual e liste bloqueios. Não excluir Pinterest, TikTok, perfis pessoais ou comunitários por decisão editorial unilateral.

Para BAIXA/post, cada diretório é uma sessão separada; use import_session.py ou session_plan.py --folders (nunca misturar pastas). Quando houver foto com prefixo X/x, ela é sempre F01 [X] e capa obrigatória (`media[0]`) em todos os perfis. Se o conjunto mostrar Natal e Ano Novo, explore a narrativa dos dois cenários; se mostrar apenas Natal, não afirmar que as imagens mostram Ano Novo. Três fotos complementares são suficientes. Adapte as legendas ao visual real e a todos os perfis habilitados, com aprovação.

V5: preencher horários o quanto antes respeitando capacidade e janela. A mesma pasta só deve originar um post por perfil. Priorize carrosséis no feed, vídeos reais em Reels/TikTok quando mais adequados, e Pin individual ou vídeo com capa no Pinterest. Informe format, media_ids ou video_id no JSON de legendas por perfil. Backlog é pendência, não erro geral.
