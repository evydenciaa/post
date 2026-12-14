---
name: evydencia-publish
description: Enviar mídia autorizada, agendar publicações aprovadas e reconciliar falhas no iHatePosting.
---
Leia docs/workflow.md e skill oficial ihateposting. Valide o plano local com tools/post.py; confirme aprovação explícita na conversa. Descubra contas e settings; use CLI upload para cada hash ainda sem path remoto confirmado. Registre tentativas e resultados no ledger local antes/depois de cada operação; não execute duas sessões publicadoras simultaneamente. Use posts:create com -c, -m, -s, -i e tipo schedule somente após confirmar sintaxe --help e regras do perfil; para payload complexo use --json conforme skill oficial. Nunca misture caminho local com path remoto. Em timeout pare, marque UNKNOWN e consulte posts:list no intervalo relevante; não repita enquanto não houver reconciliação inequívoca. Confirme ID, conta, data e estado remoto; reporte separadamente agendado, publicado, erro e incerto. Não apague nem altere posts sem autorização.
