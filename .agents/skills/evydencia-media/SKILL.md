---
name: evydencia-media
description: Inventariar, selecionar e validar qualidade de fotos, carrosséis e vídeos locais antes de publicação.
---
Execute python tools/post.py inventory. Use SHA256 para deduplicação exata; agrupe sessões e semelhanças visuais com revisão humana. Não conclua conteúdo visual apenas pelo nome. Verifique autorização de imagem. Preserve originais; derivados ficam em workspace/exports. Prefira exportação única de alta qualidade, sRGB e sem corte automático de rostos; para feed, mantenha proporção consistente no carrossel, incluindo horizontais. Use ffprobe para dimensões, duração, codec; FFmpeg só em cópias quando preciso. Confira regras atuais de cada perfil. Não faça upload nesta etapa.
