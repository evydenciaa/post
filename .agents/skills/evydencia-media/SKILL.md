---
name: evydencia-media
description: Inventariar, selecionar e validar qualidade de fotos, carrosséis e vídeos locais antes de publicação.
---
Execute python tools/post.py inventory. Use SHA256 para deduplicação exata; agrupe sessões e semelhanças visuais com revisão humana. Não conclua conteúdo visual apenas pelo nome. Verifique autorização de imagem. Preserve originais; derivados ficam em workspace/exports. Prefira exportação única de alta qualidade, sRGB e sem corte automático de rostos; para feed, mantenha proporção consistente no carrossel, incluindo horizontais. Use ffprobe para dimensões, duração, codec; FFmpeg só em cópias quando preciso. Confira regras atuais de cada perfil. Não faça upload nesta etapa.

Para entrada BAIXA/post leia docs/photo-sessions.md e use tools/import_session.py --folder "CAMINHO". A ferramenta importa somente JPEGs da pasta explícita e cria manifest, exportações privadas sem redimensionar e contact sheet. Use somente manifest atual para esta sessão; não publique a contact sheet. Examine a capa e as fotos; três fotos complementares já formam um bom carrossel. Não inventar significado de prefixos nem usar dados pessoais no texto. Verifique consentimento; comparar hash de origem e exportação com histórico local.
