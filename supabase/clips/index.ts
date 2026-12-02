// Edge Function "clips" — seção Clips do QG (agente de clips para os anúncios do ML).
// Login: Authorization: Bearer <jwt do Supabase>; entra o gestor ou quem tem o acesso "clips" em app_acessos.
//   listar                         → vídeos recentes, saldo das APIs e teto
//   criar  { itens:[{ml_url,fab_url?,obs?}] } → cria um lote e manda o agente ler os anúncios
//   aprovar { id }                 → aprova o roteiro e manda produzir (acima do teto, só o gestor)
//   refazer { id, obs }            → manda reescrever o roteiro com a observação
//   cancelar { id }
//   eventos { id }                 → passo a passo do agente
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const ANON = Deno.env.get("SUPABASE_ANON_KEY") ?? "";
const URL_BASE = Deno.env.get("SUPABASE_URL")!;
const sb = createClient(URL_BASE, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
const pick = (...ks: string[]) => ks.map((k) => Deno.env.get(k)).find((v) => v) ?? "";
const GH_TOKEN = pick("CLIPS_GH_TOKEN", "GITHUB_TOKEN", "GH_TOKEN", "WEBHOOK_GH_TOKEN");
const GH_REPO = "ncvcabofrio-arch/clips-agente";
const TETO = 1.0;
const CORS = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "authorization, content-type, apikey, x-client-info", "Access-Control-Allow-Methods": "POST, OPTIONS" };
const j = (o: unknown, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { ...CORS, "Content-Type": "application/json" } });

async function quem(req: Request) {
  const jwt = (req.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "").trim();
  if (!jwt || jwt === ANON) return null;
  const r = await fetch(`${URL_BASE}/auth/v1/user`, { headers: { apikey: ANON, Authorization: `Bearer ${jwt}` } }).catch(() => null);
  const u = r?.ok ? await r.json().catch(() => null) : null;
  if (!u?.id || !u?.email || u?.aud !== "authenticated") return null;
  const [ac, eq] = await Promise.all([
    sb.from("app_acessos").select("painel").eq("user_id", u.id).eq("painel", "clips"),
    sb.from("equipe").select("id,nome,gestor,ativo").eq("email", String(u.email).toLowerCase()).maybeSingle()]);
  const eu = eq.data;
  if (!eu?.ativo) return null;
  if (!eu.gestor && !(ac.data ?? []).length) return null;
  return eu;
}

async function disparar(acao: string, video_id: number) {
  if (!GH_TOKEN) throw new Error("sem token do GitHub na função");
  const r = await fetch(`https://api.github.com/repos/${GH_REPO}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${GH_TOKEN}`, Accept: "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "clips" },
    body: JSON.stringify({ event_type: "clips", client_payload: { acao, video_id } }),
  });
  if (r.status >= 300) throw new Error(`GitHub ${r.status}: ${(await r.text()).slice(0, 150)}`);
}

async function assinar(path: string | null, seg = 3600, download?: string) {
  if (!path) return null;
  const { data } = await sb.storage.from("clips").createSignedUrl(path, seg, download ? { download } : undefined);
  return data?.signedUrl ?? null;
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return j({ error: "use POST" }, 405);
  const eu = await quem(req);
  if (!eu) return j({ error: "Sem acesso à seção Clips. Fale com o Danillo." }, 403);
  let b: any = {};
  try { b = await req.json(); } catch { /* ok */ }
  try {
    if (b.acao === "listar") {
      const vs = (await sb.from("clips_videos").select("id,lote,criado_em,criado_por,ml_url,fab_url,obs,status,etapa,nome,roteiro,previsto_usd,custo,auditoria,video_path,capa_path,folha_path,duracao,erro,pronto_em,aprovado_por")
        .order("id", { ascending: false }).limit(60)).data ?? [];
      const saida = [];
      for (const v of vs) {
        const r: any = v.roteiro ?? null;
        saida.push({ ...v, roteiro: r ? { ...r, _fotos: undefined } : null,
          fotos_url: r ? await assinar(`v/${v.id}/fotos.jpg`) : null,
          capa_url: await assinar(v.capa_path), folha_url: await assinar(v.folha_path),
          video_url: await assinar(v.video_path, 3600), baixar_url: await assinar(v.video_path, 3600, `${v.nome ?? "clip"}.mp4`) });
      }
      const s = (await sb.from("clips_saldo").select("dados,atualizado_em").eq("id", 1).maybeSingle()).data;
      return j({ eu: { nome: eu.nome, gestor: !!eu.gestor }, teto: TETO, saldo: s, videos: saida });
    }
    if (b.acao === "criar") {
      const itens = (Array.isArray(b.itens) ? b.itens : []).filter((i: any) => /mercadoli[vb]re|MLB/i.test(String(i?.ml_url ?? ""))).slice(0, 15);
      if (!itens.length) return j({ error: "Cole pelo menos um link de anúncio do Mercado Livre." }, 400);
      const lote = new Date().toISOString().slice(0, 16).replace("T", " ") + " · " + eu.nome;
      const ins = await sb.from("clips_videos").insert(itens.map((i: any) => ({
        lote, criado_por: eu.id, ml_url: String(i.ml_url).trim().slice(0, 1000),
        fab_url: i.fab_url ? String(i.fab_url).trim().slice(0, 1000) : null, obs: i.obs ? String(i.obs).slice(0, 500) : null,
      }))).select("id");
      if (ins.error) return j({ error: ins.error.message }, 400);
      for (const r of ins.data ?? []) await disparar("analisar", r.id);
      return j({ ok: true, criados: (ins.data ?? []).length });
    }
    const id = Number(b.id);
    if (!id) return j({ error: "falta o id" }, 400);
    const v = (await sb.from("clips_videos").select("id,status,previsto_usd,obs,nome").eq("id", id).maybeSingle()).data;
    if (!v) return j({ error: "vídeo não encontrado" }, 404);
    if (b.acao === "eventos") {
      const ev = (await sb.from("clips_eventos").select("msg,criado_em").eq("video_id", id).order("id")).data ?? [];
      return j({ eventos: ev });
    }
    if (b.acao === "aprovar") {
      if (v.status === "aguardando_gestor" && !eu.gestor) return j({ error: `Passa do teto de US$ ${TETO.toFixed(2)}: precisa do ok do Danillo.` }, 403);
      if (!v.nome) return j({ error: "Ainda não tem roteiro: use Refazer roteiro." }, 400);
      if (!["roteiro", "aguardando_gestor", "erro"].includes(v.status)) return j({ error: "Este vídeo não está esperando aprovação." }, 400);
      await sb.from("clips_videos").update({ status: "fila", etapa: "na fila", aprovado_por: eu.id, aprovado_em: new Date().toISOString(), erro: null }).eq("id", id);
      await disparar("produzir", id);
      return j({ ok: true });
    }
    if (b.acao === "refazer") {
      const obs = String(b.obs ?? "").trim().slice(0, 500);
      await sb.from("clips_videos").update({ status: "novo", etapa: "na fila", obs: obs || v.obs, erro: null }).eq("id", id);
      await disparar("analisar", id);
      return j({ ok: true });
    }
    if (b.acao === "cancelar") {
      await sb.from("clips_videos").update({ status: "cancelado", etapa: null }).eq("id", id);
      return j({ ok: true });
    }
    return j({ error: "acao invalida" }, 400);
  } catch (e) {
    return j({ error: String(e) }, 500);
  }
});
