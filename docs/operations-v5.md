# Operação V5 — Natal, máxima capacidade útil
## Cadência
Janelas iniciais BRT 08:00–12:30, 13:00–16:30, 17:00–22:00. Metas experimentais por perfil/dia: Instagram 10 (60 min), Facebook 6 (120 min), TikTok 4 (180 min), Pinterest 5 (120 min). Com 6/5/1/1 perfis, teto teórico 99 posts/dia; não é limite oficial, nem garantia de capacidade. Consulte plano, schemas, histórico, insights e restrições da conta; preferências locais só apertam cadência. Preencher dias mais próximos primeiro; dentro do dia usar janelas medidas, completar com alternativas. Não inventar insights. Nunca contornar bloqueio/rate limit. Após 20/12, sem ofertas vencidas; até 25/12 conteúdo de marca.
## Sessões
Uma pasta explicitamente informada = uma sessão. Identidade por caminho normalizado e assinatura do conjunto de hashes de origem (detecta cópia integral em outro caminho). SQLite reserva por workspace/perfil/identidade e conserva hash da foto e variante. Planos antigos no workspace contam como ocupados e são preservados. Se já planejado, consultar o arquivo e retomar, não gerar outro. Se faltarem destinos, reexecutar com mesmas pastas e novo intervalo; só destinos faltantes são planejados. Planos vencidos ou cancelados exigem revisão manual, não remoção automática. Planos históricos sem assinatura não são migrados automaticamente, por isso conservar arquivos e reconciliar com calendário remoto antes de operar. Uma estação/operador por vez; geração de planos não é transação distribuída.
## Fotos e vídeo
JPEG horizontal original e capa X preservados. MP4 H.264/AAC importado por remux (sem reencodar; não garante remoção de todo metadado embutido no stream; revisão antes de upload). FFmpeg/FFprobe necessários. Analisar vídeo integral, direitos do áudio, texto visível, privacidade, duração, dimensões e codec por conta. Nenhuma transcodificação automática ou slideshow artificial. Selecionar carrossel OU vídeo por perfil; Pinterest vídeo exige foto de capa. Se fotos e vídeo coexistem, o padrão é foto/carrossel; agente escolhe explicitamente vídeo quando fizer sentido. A capa X é primeira foto ou capa Pinterest; vídeo em outras redes segue requisitos oficiais, sem afirmar que a capa X será aplicada pelo provedor.
JSON editorial por sessão e alias: {"0":{"estudio-ig":{"caption":"Legenda final","format":"carousel","media_ids":["F01","F02"]},"estudio-tt":{"caption":"Legenda final","format":"video","video_id":"F03","title":"Natal em Tijucas"}}}. Escolha baseada na análise visual real. Nunca enviar TODO. O lint valida estrutura, não veracidade, permissão ou qualidade artística.
## Fontes
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/SKILL.md
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/PROVIDER_SETTINGS.md
- https://developers.tiktok.com/docs/en/content-sharing-guidelines
- https://developers.tiktok.com/docs/en/content-posting-api-reference-photo-post
- https://developers.tiktok.com/docs/en/content-posting-api-reference-direct-post
- https://developers.facebook.com/docs/graph-api/reference/shadow-ig-user/content_publishing_limit/
- https://developers.pinterest.com/docs/work-with-organic-content-and-users/create-boards-and-pins/

Teste sintético de vídeo MP4 no CI (sem fotos/vídeos de clientes), teste de capacidade em 13 contas e teste de backlog. O estado de reserva da pasta também é consultado no planejamento. Planos existentes continuam exigindo revisão de agenda, legenda e autorização; ALREADY_PLANNED significa que existe um plano/reserva, não que a publicação ocorreu.
