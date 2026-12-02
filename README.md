# Agente de clips — Ponto Musical

Gera os vídeos verticais (1080x1920, 40 a 55 s, narrados) do **Clips** dos anúncios do Mercado Livre.
A equipe usa pela seção **Clips** do QG: cola o link do anúncio, aprova o roteiro e baixa o MP4.

## Como funciona
1. **QG → Clips** grava o pedido no Supabase (Edge Function `clips`) e dispara este repositório (`repository_dispatch`).
2. **analisar** (~3 min): lê o anúncio pela API do ML (ficha, perguntas, avaliações), a página do fabricante e as fotos;
   o Claude escreve personas, objeções e o roteiro (7 a 9 cenas) seguindo `agente/manual.md`. Mostra o custo previsto.
3. Quem tem acesso aprova até o teto (US$ 1 por vídeo). Acima disso, só o gestor.
4. **produzir** (~20 min): foto de estúdio (Nano Banana) com os pixels reais do produto, 2 cenas com movimento (MiniMax H3),
   narração (ElevenLabs), closes com movimento sobre as fotos reais, **auditoria** das cenas do H3 pelo Claude
   (usa só o trecho fiel; o resto vira movimento na foto, sem novo gasto), música, legendas e acabamento no Remotion.
5. O vídeo vai para o Supabase Storage (privado) e aparece no QG para assistir e baixar. É descartado 15 dias depois.

## Segredos (Settings → Secrets and variables → Actions)
`ANTHROPIC_API_KEY`, `APIYI_API_KEY`, `ELEVENLABS_API_KEY`, `CLIPS_GITHUB_TOKEN` (escrita só no `clips-ml-imagens`),
`SUPABASE_URL`, `SUPABASE_KEY` e, para mostrar o saldo da APIYI, `APIYI_ACCESS_TOKEN` (token pessoal `nap_...` com Profile · Read).

## Repositório público
Os logs das execuções são públicos: o agente só registra passos ("cena 3 aprovada"), nunca chave, cliente ou pedido.
Nada de dado da loja fica no repositório: fotos de trabalho, vídeos e roteiros ficam no Supabase.
