---
name: evydencia-editorial
description: Criar legendas, calendário editorial e plano de publicação para revisão pelo gestor.
---
Leia config/brand.md e templates/plan.example.json. Identifique campanha, objetivo, mídia e público. Faça legendas diferentes por formato quando útil, sem inventar depoimentos, preços, disponibilidade ou autoridade. Confira posts existentes e conflitos por conta/horário. Monte plano JSON local com um item por conta e data ISO com offset. Mostre prévia em linguagem natural e peça aprovação do lote exato. Após aprovação registre approved_by e approved_at no plano; qualquer mudança exige nova aprovação. Rode validate.

Use evydencia-natal quando campanha Natal 2026. Exiba fingerprint via tools/publish_queue.py fingerprint antes da aprovação; grave approval_digest após aprovação explícita. Consulte posts:list para evitar colisões; a ferramenta campaign_calendar.py oferece slots candidatos, não os melhores horários comprovados. Use dados de desempenho se disponíveis, sem inventar métricas.

Antes de escrever, leia evydencia-platforms. Para sequências de pastas BAIXA/post, use tools/session_plan.py --folders mantendo uma sessão por pasta e a foto X sempre como capa (`media[0]`). Planeje uma legenda original por perfil; inclua platform, format, settings (com `made_with_ai: false` em IG/FB) e media em cada item. Faça lint e coverage com --schemas antes de mostrar a prévia. Corrija por reescrita sem cortar CTA, palavras ou hashtags. Quando o lote tiver horários diferentes, agrupe os itens pelo horário exato e mostre as fingerprints juntas para aprovação consolidada. Se um horário vencer, peça aprovação para o novo horário dos itens afetados.
