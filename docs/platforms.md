# Matriz de publicação — verificação 14/12/2026
Fonte operacional: integrationList + integrationSchema (Instagram, Facebook, TikTok, Pinterest), e skill oficial do fornecedor. Na auditoria: 6 Instagram, 5 Facebook, 1 TikTok, 1 Pinterest; todos habilitados. Descoberta atual prevalece. Não persistir IDs no Git.

| Rede | Teto legenda no schema | Título separado | Meta editorial | Fotos / vídeos |
|---|---:|---:|---|---|
| Instagram | 2200 | — | 250–650 | foto, carrossel, vídeo/reel, story foto única |
| Facebook | 63206 | opcional vídeo, sem teto no schema | 200–550 | foto, álbum de fotos, vídeo único, story foto/vídeo |
| TikTok | 2000 | 90 | 100–350 | foto única, carrossel de fotos, vídeo único |
| Pinterest | 500 | 100 | 120–350 | Pin foto; vídeo com imagem de capa |

Metas e tetos de quantidade locais são decisões editoriais, não limites oficiais. Instagram/Facebook/TikTok: até 8 fotos no projeto, sempre conferir limites vivos; Pinterest: um Pin foto por operação para evitar semântica ambígua. O schema informa até 5 fotos, mas não garante carrossel orgânico. TikTok nativo informa até 35 fotos; descrição foto 4000 e vídeo 2200 unidades UTF-16, mas schema iHatePosting retorna 2000. Use menor limite. Vídeos não misturados a fotos neste projeto, exceto capa obrigatória de Pinterest. Story de Instagram: política local somente foto pois schema garante foto única; vídeo em story exige confirmação específica e atualização de regras. Facebook story: um arquivo por item, pois fornecedor publica cada anexo separadamente.

## Legendas
- Instagram: gancho emocional na primeira linha, 2–3 parágrafos curtos, CTA e hashtags regionais relevantes; sem excesso.
- Facebook: linguagem familiar/local, explique localização e contexto, CTA com link confirmado quando pertinente. Não usar preview card em postagem com fotos.
- TikTok: frase curta e natural, contexto de Natal, CTA simples; título distinto até 90. DIRECT_POST para publicar. UPLOAD não publica. Confirmar privacidade e divulgações comerciais; não inventar settings.
- Pinterest: título pesquisável até 100, descrição com termos como fotos de Natal em Tijucas, fotografia de família; link confirmado e board numérico descoberto. Vídeo + capa.
- Conte UTF-16 por segurança, incluindo emoji, espaços e hashtags. Não cortar por substring. Reescreva preservando CTA e sentido. O lint bloqueia excesso; metas curtas são orientação.
- Para feed fotográfico preserve originais, sRGB e proporção consistente; 4:5, horizontal ou quadrado conforme preview. Para vídeos preferir MP4 H.264/AAC e 9:16 quando apropriado, mas conferir regras/codec/duração/resolução/tamanho vivos, não prometer limites universais. Não esticar fotos.

## Verificação
1. Exportar lista atual de integrações para workspace/state/integrations.json (array ou {"output":[...]}, objetos id, platform, disabled).
2. Gerar plano de campanha com todos os habilitados. python tools/platform_rules.py coverage PLANO SNAPSHOT. Reporta faltantes, desconhecidos, desabilitados e plataforma divergente. Rodar no plano de campanha completo, não em lote parcial.
3. python tools/platform_rules.py lint PLANO. Pode rodar antes da aprovação; não consulta API nem prova codec. Validação de fila chama o mesmo lint por item.
4. integrations:settings ID antes de agendar; MCP integrationSchema antes de scheduling. Conferir permissões, limites de arquivo e parâmetros aplicáveis por tipo (mantendo sempre `made_with_ai: false` no estúdio). Reaprovar se conteúdo mudar.

## Fontes
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/SKILL.md
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/PUBLISHING.md
- https://github.com/iHatePostingOrg/iHatePosting-Agent/blob/main/PROVIDER_SETTINGS.md
- https://developers.tiktok.com/docs/en/content-posting-api-reference-photo-post
- https://developers.tiktok.com/docs/en/content-posting-api-reference-direct-post
- https://developers.pinterest.com/docs/work-with-organic-content-and-users/create-boards-and-pins/

## Exemplos de voz da marca
Veja templates/captions.natal.example.json. Cada texto tem um objetivo diferente, não é para replicar literalmente em todos os perfis. Antes de 20/12, use CTA de agendamento e oferta somente quando confirmados; depois, use retrospectiva/agradecimento. O arquivo de exemplos não é um plano de publicação.
