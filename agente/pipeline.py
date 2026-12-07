#!/usr/bin/env python3
"""Agente de clips da Ponto Musical.
    python3 pipeline.py analisar <video_id>   -> lê o anúncio, escreve personas + roteiro + custo previsto (status 'roteiro')
    python3 pipeline.py produzir <video_id>   -> estúdio, H3, narração, closes, auditoria, montagem e render (status 'pronto')
    python3 pipeline.py saldo                 -> atualiza o saldo das APIs mostrado no painel
    python3 pipeline.py limpar                -> descarta vídeos e registros antigos
"""
import base64
import random, hashlib, json, os, re, shutil, subprocess, sys, time, traceback
from pathlib import Path
import requests
from PIL import Image, ImageChops, ImageDraw
import comum as c, claude, coleta

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
TRAB = Path(os.environ.get("CLIPS_TRAB", "/tmp/clips"))
APIYI = "https://api.apiyi.com"
FIM = "Gostou? Salve nos favoritos e siga a Ponto Musical."
CORES = ["#0ea5e9", "#16a34a", "#7c3aed", "#dc2626", "#d97706", "#0891b2", "#be185d"]


def apiyi_h():
    return {"Authorization": "Bearer " + os.environ["APIYI_API_KEY"]}


# ---------------------------------------------------------------- analisar
def titulo_ml(url):
    try:
        r = c.sb("GET", "anuncios_info", {"select": "titulo", "item_id": f"eq.{coleta.item_id(url)}", "limit": "1"}) or []
        return r[0]["titulo"] if r else ""
    except Exception:
        return ""


class SemFotoInteira(Exception):
    pass


def analisar(vid):
    v = c.video(vid)
    c.atualizar(vid, status="analisando", etapa="lendo o anúncio", erro=None, nome=None, roteiro=None, previsto_usd=None)
    pasta = TRAB / str(vid)
    shutil.rmtree(pasta, ignore_errors=True)
    fotos_dir = pasta / "fotos"
    an = coleta.anuncio(v["ml_url"])
    c.evento(vid, f"anúncio {an['id']}: {len(an['perguntas'])} perguntas, {len(an['avaliacoes'])} avaliações")
    fab_url = v.get("fab_url")
    link_obs = re.search(r"https?://\S+", v.get("obs") or "")
    if link_obs:  # o Rodrigo pode colar o site do fabricante no "Refazer roteiro"
        fab_url = link_obs.group(0).rstrip(").,")
        c.atualizar(vid, fab_url=fab_url)
    fab = coleta.fabricante(fab_url)
    c.atualizar(vid, etapa="baixando as fotos")
    fotos = coleta.baixar_fotos(fab["fotos"], fotos_dir, "f", limite=12) + coleta.baixar_fotos(an["fotos"], fotos_dir, "m", limite=10)
    if not fotos:
        raise RuntimeError("nenhuma foto do produto foi baixada (fabricante e ML)")
    folha = coleta.folha_numerada(fotos_dir, fotos, pasta / "folha_fotos.jpg")
    c.subir(f"v/{vid}/fotos.jpg", folha, "image/jpeg")
    c.evento(vid, f"{len(fotos)} fotos baixadas")
    irmaos = c.sb("GET", "clips_videos", {"lote": f"eq.{v['lote']}", "id": f"neq.{vid}", "select": "id,ml_url,obs"}) or []
    pedido = {
        "anuncio_ml": {k: an[k] for k in ("titulo", "atributos", "descricao", "perguntas", "avaliacoes", "nota_media", "total_avaliacoes")},
        "fabricante_texto": fab["texto"],
        "observacao_do_rodrigo": v.get("obs") or "",
        "irmaos": [{"titulo": titulo_ml(i["ml_url"]), "obs": i.get("obs")} for i in irmaos],
        "fotos": [f"{i + 1}: {f['w']}x{f['h']} ({'fabricante' if f['arquivo'].startswith('f') else 'anúncio ML'})" for i, f in enumerate(fotos)],
    }
    c.atualizar(vid, etapa="escrevendo o roteiro")
    manual = (AQUI / "manual.md").read_text()
    conteudo = [{"type": "text", "text": "Pedido (JSON):\n" + json.dumps(pedido, ensure_ascii=False)},
                {"type": "text", "text": "Folha com as fotos numeradas:"}, claude.img_bloco(folha, lado=1800)]
    for f in fotos[:12]:  # fotos individuais menores, para ler detalhes
        conteudo.append(claude.img_bloco(fotos_dir / f["arquivo"], lado=900, qualidade=80))
    for tentativa in range(2):  # às vezes o JSON vem embrulhado ou sem as cenas: tenta de novo uma vez
        rot, _ = claude.perguntar(vid, manual, conteudo, max_tokens=12000, json_saida=True)
        if not rot.get("cenas"):
            dentro = [v for v in rot.values() if isinstance(v, dict) and v.get("cenas")]
            if dentro:
                rot = dentro[0]
            elif isinstance(rot.get("cenas"), str):
                try:
                    rot["cenas"] = json.loads(rot["cenas"])
                except Exception:
                    pass
        try:
            rot = validar(rot, len(fotos))
            break
        except SemFotoInteira:
            raise RuntimeError("nenhuma foto mostra o produto inteiro (só detalhes ou a traseira). Cole o link da página do "
                               "produto no site da marca no campo do Refazer roteiro e clique em Refazer roteiro.")
        except RuntimeError as ex:
            if tentativa:
                raise
            c.evento(vid, f"roteiro veio incompleto ({ex}): pedindo de novo")
    rot["_fotos"] = fotos
    nh3 = sum(1 for x in rot["cenas"] if x["tipo"] == "h3")
    v2 = c.video(vid)
    previsto = round(c.custo_total(v2["custo"]) + c.PRECO["estudio"] + nh3 * c.PRECO["h3_5s"] + 0.08, 3)
    st = "roteiro" if previsto <= c.TETO_USD else "aguardando_gestor"
    c.atualizar(vid, status=st, etapa=None, roteiro=rot, nome=rot["nome"], slug=rot["slug"], previsto_usd=previsto)
    c.evento(vid, f"roteiro pronto: {len(rot['cenas'])} cenas, previsto US$ {previsto:.2f}")


def validar(r, nfotos):
    if r.get("foto_inteira") is False:
        raise SemFotoInteira()
    cenas = r.get("cenas") or []
    if not (6 <= len(cenas) <= 10):
        raise RuntimeError(f"roteiro com {len(cenas)} cenas (esperado 7 a 9)")
    nome = r.get("nome", "").strip()
    r["slug"] = re.sub(r"[^a-z0-9]", "", (r.get("slug") or nome).lower())[:40] or "produto"
    for i, x in enumerate(cenas):
        x["fala"] = x.get("fala", "").strip()
        x["legenda"] = (x.get("legenda") or x["fala"]).strip()
        if x["tipo"] not in ("h3", "kb"):
            x["tipo"] = "kb"
        if x["tipo"] == "kb":
            pl = []
            for p in (x.get("planos") or [])[:2]:
                f = p.get("foto")
                if f != "estudio":
                    try:
                        f = int(f)
                    except Exception:
                        continue
                    if not 1 <= f <= nfotos:
                        continue
                rec = p.get("recorte")
                if rec and (len(rec) != 4 or not (0 <= rec[0] < rec[2] <= 1 and 0 <= rec[1] < rec[3] <= 1)):
                    rec = None
                pl.append({"foto": f, "recorte": rec, "alt": min(max(float(p.get("alt") or 0.4), 0.28), 0.55)})
            x["planos"] = pl or [{"foto": "estudio", "recorte": None, "alt": 0.4}]
        else:
            x["mov"] = x.get("mov") if x.get("mov") in ("arcR", "arcL") else ("arcR" if i == 0 else "arcL")
    final = f"{nome}. {FIM}"
    cenas[-1]["fala"] = final
    cenas[-1]["legenda"] = final
    cenas[-1]["tipo"] = "kb"
    cenas[0]["card"] = None
    cenas[-1]["card"] = None
    for x in cenas[1:-1]:
        cd = x.get("card")
        x["card"] = [str(cd[0])[:18], str(cd[1])[:32]] if isinstance(cd, list) and len(cd) == 2 else [nome[:18], ""]
    h3 = [i for i, x in enumerate(cenas) if x["tipo"] == "h3"]
    for i in h3[2:]:
        cenas[i]["tipo"] = "kb"
        cenas[i]["planos"] = [{"foto": "estudio", "recorte": None, "alt": 0.4}]
    try:
        r["estudio"]["foto"] = min(max(int(r["estudio"]["foto"]), 1), nfotos)
    except Exception:
        r.setdefault("estudio", {})["foto"] = 1
    r["capa"] = {"titulo": str(r.get("capa", {}).get("titulo") or nome)[:18], "subtitulo": str(r.get("capa", {}).get("subtitulo") or "")[:40]}
    return r


# ---------------------------------------------------------------- produzir
def recorte_png(src, dst):
    c.run(["python3", AQUI / "recorte.py", src, dst], capture_output=True)


def compor(q, src, alt):
    c.run(["python3", AQUI / "compor_branco.py", q, src, f"--alt={alt}", "--plano"], capture_output=True)


def bbox_branco(im):
    bg = Image.new("RGB", im.size, (255, 255, 255))
    d = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 25 else 0)
    return d.getbbox() or (0, 0, im.width, im.height)


def fazer_plano(fotos_dir, fotos, p, q, est):
    if p["foto"] == "estudio":
        shutil.copy(est, q)
        return
    arq = fotos_dir / fotos[p["foto"] - 1]["arquivo"]
    im0 = Image.open(arq).convert("RGB")
    W, H = im0.size
    g = im0.convert("L")
    borda = [g.getpixel((x, y)) for x in range(0, W, max(1, W // 40)) for y in (2, H - 3)] + \
            [g.getpixel((x, y)) for y in range(0, H, max(1, H // 40)) for x in (2, W - 3)]
    if sum(borda) / len(borda) < 232 and not p["recorte"]:  # close que ocupa o quadro: tela cheia 9:16
        tw = min(W, int(H * 9 / 16)); th = int(tw * 16 / 9)
        if th > H:
            th = H; tw = int(H * 9 / 16)
        x0, y0 = (W - tw) // 2, (H - th) // 2
        im0.crop((x0, y0, x0 + tw, y0 + th)).resize((1536, 2752), Image.LANCZOS).save(q, quality=94)
        return
    src = arq
    if p["recorte"]:
        x0, y0, x1, y1 = bbox_branco(im0); w, h = x1 - x0, y1 - y0
        r = p["recorte"]
        im = im0.crop((x0 + int(r[0] * w), y0 + int(r[1] * h), x0 + int(r[2] * w), y0 + int(r[3] * h)))
        pad = Image.new("RGB", (im.width + 80, im.height + 80), "white"); pad.paste(im, (40, 40))
        src = q.with_name(q.stem + "_src.jpg"); pad.save(src, quality=95)
    compor(q, src, p["alt"])


def estudio(vid, rot, fotos_dir, fotos, pasta):
    """Foto de estúdio (Nano Banana, US$ 0,09) com os pixels reais do produto recolocados. Falhou o alinhamento: foto oficial em fundo branco."""
    e = rot["estudio"]
    src = fotos_dir / fotos[e["foto"] - 1]["arquivo"]
    A = pasta / "A.png"; ia = pasta / "ia_A.png"; est = pasta / "est_A.jpg"
    recorte_png(src, A)
    guardado = c.baixar_storage(f"v/{vid}/est_A.jpg")  # já pago numa tentativa anterior: não gasta de novo
    if guardado:
        est.write_bytes(guardado)
        c.evento(vid, "estúdio: reaproveitado da tentativa anterior")
        return est
    P = (f"Place {e.get('objeto_en', 'this exact product')}, unchanged, in a bright white photo studio presentation set: seamless white backdrop, matte white surface, "
         "soft diffused studio lighting from above and the left, a soft natural contact shadow, subtle reflections, premium product presentation photography. "
         f"The product is {e.get('posicao_en', 'centered, seen from the same angle as the photo, filling about 85% of the frame width')}. "
         "The product stays EXACTLY as in the input photo: same shape, proportions, colors, every knob, button, jack, string, LED, printed label and logo; do not redraw, add, remove or duplicate anything. "
         "Vertical 9:16 composition, product centered slightly below the middle. No people, no hands, no cables, no other objects, no text.")
    corpo = {"contents": [{"parts": [{"text": P}, {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(src.read_bytes()).decode()}}]}],
             "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16", "imageSize": "2K"}}}
    ok = False
    try:
        r = requests.post(f"{APIYI}/v1beta/models/gemini-3-pro-image:generateContent", json=corpo, headers=apiyi_h(), timeout=300)
        c.somar_custo(vid, "apiyi", c.PRECO["estudio"])
        if r.status_code == 200:
            parts = r.json()["candidates"][0]["content"]["parts"]
            img = [p for p in parts if "inlineData" in p]
            ia.write_bytes(base64.b64decode(img[0]["inlineData"]["data"]))
            o = c.run(["python3", AQUI / "alinhar.py", ia, A, est], capture_output=True, text=True, check=False)
            m = re.search(r"diferenca media no produto: ([\d.]+)", o.stdout or "")
            dif = float(m.group(1)) if m else 999
            ok = o.returncode == 0 and dif <= 40
            c.evento(vid, f"estúdio: alinhamento {'ok' if ok else 'falhou'} (diferença {dif})")
        else:
            c.evento(vid, f"estúdio: APIYI respondeu {r.status_code}")
    except Exception as ex:
        c.evento(vid, f"estúdio: erro {str(ex)[:120]}")
    if not ok:  # quadro seguro: foto oficial centralizada em fundo branco
        compor(est, src, 0.55 if Image.open(src).height > Image.open(src).width * 1.4 else 0.40)
    try:
        c.subir(f"v/{vid}/est_A.jpg", est, "image/jpeg")
    except Exception:
        pass
    return est


def hospedar(vid, slug, est):
    """Publica o primeiro quadro no GitHub Pages (o H3 baixa de lá) e espera ficar no ar."""
    repo = "ncvcabofrio-arch/clips-ml-imagens"
    destino = f"agente/{slug}-{vid}-{int(time.time())}/est_A.jpg"
    h = {"Authorization": "Bearer " + os.environ["CLIPS_GITHUB_TOKEN"], "Accept": "application/vnd.github+json"}
    corpo = {"message": f"quadro {slug}", "content": base64.b64encode(est.read_bytes()).decode()}
    for tentativa in range(8):  # vários vídeos ao mesmo tempo disputam o mesmo ramo (409): espera e tenta de novo
        r = requests.put(f"https://api.github.com/repos/{repo}/contents/{destino}", headers=h, timeout=60, json=corpo)
        if r.status_code < 300:
            break
        if r.status_code not in (409, 422, 500, 502, 503) or tentativa == 7:
            raise RuntimeError(f"GitHub Pages: {r.status_code} {r.text[:150]}")
        time.sleep(5 + random.random() * 20)
    url = f"https://ncvcabofrio-arch.github.io/clips-ml-imagens/{destino}"
    for _ in range(120):
        if requests.head(url, timeout=20).status_code == 200:
            return url
        time.sleep(10)
    raise RuntimeError("o quadro não ficou no ar no GitHub Pages em 20 min")


MOV = {"arcR": "Very slow smooth camera arc a little to the right around the product, keeping the same distance; soft studio light gently sweeps across it.",
       "arcL": "Very slow smooth camera arc a little to the left around the product, keeping the same distance; soft studio light gently sweeps across it."}


def enviar_h3(vid, rot, cena, url):
    obj, parts = rot["h3"].get("objeto_en", "product"), rot["h3"].get("partes_en", "detail")
    prompt = (f"Premium product presentation video in a bright white photo studio. {MOV[cena['mov']]} Keep the {obj} exactly as in the first frame: "
              f"same shape, proportions, colors, every {parts}, printed label and logo; do not add, remove, duplicate or change anything. "
              "The camera never zooms in close and never cuts to another shot. No people, no hands, NO cables anywhere in the shot; every jack is empty. "
              "Nothing new enters the frame, no on-screen text.")
    corpo = {"model": "MiniMax-H3", "content": [{"type": "text", "text": prompt},
             {"type": "image_url", "image_url": {"url": url}, "role": "first_frame"}],
             "resolution": "768P", "duration": 5, "ratio": "9:16"}
    r = requests.post(f"{APIYI}/hailuo/v2/video_generation", json=corpo, headers=apiyi_h(), timeout=90)
    if r.status_code != 200:
        raise RuntimeError(f"H3 recusou ({r.status_code}): {r.text[:200]}")
    c.somar_custo(vid, "apiyi", c.PRECO["h3_5s"])
    return r.json()["task_id"]


def _achar_mp4(o):
    """O link do vídeo pronto, onde quer que a APIYI o coloque (content.url, video_url, lista...)."""
    if isinstance(o, str):
        return o if o.startswith("http") and (".mp4" in o or "video" in o) else None
    if isinstance(o, dict):
        for k in ("url", "video_url", "file_url", "download_url"):
            if isinstance(o.get(k), str) and o[k].startswith("http"):
                return o[k]
        o = list(o.values())
    if isinstance(o, list):
        for x in o:
            u = _achar_mp4(x)
            if u:
                return u
    return None


def esperar_h3(task_id, destino, limite_min=25):
    t0 = time.time(); sem_link = 0
    while time.time() - t0 < limite_min * 60:
        r = requests.get(f"{APIYI}/hailuo/v2/query/video_generation/{task_id}", headers=apiyi_h(), timeout=60)
        if r.status_code == 200:
            t = r.json().get("task", {})
            if t.get("status") == "succeeded":
                url = _achar_mp4(t)
                if url:
                    d = requests.get(url, timeout=300)
                    if d.ok and len(d.content) > 10000:
                        destino.write_bytes(d.content)
                        return True
                sem_link += 1
                if sem_link >= 8:  # "pronto" mas sem vídeo: a cena vira movimento sobre a foto, sem novo gasto
                    print(f"H3 {task_id}: concluído sem link do vídeo; campos: {list((t.get('content') or {}) if isinstance(t.get('content'), dict) else [])}", flush=True)
                    return False
            if t.get("status") == "failed":
                return False
        time.sleep(15)
    return False


# --- narração (API da ElevenLabs), com cache: fala igual entre cores não grava de novo
_VOZ = {}


def voz_eleven():
    if _VOZ:
        return _VOZ["id"], _VOZ["modelo"]
    h = {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}
    vid = None
    r = requests.get("https://api.elevenlabs.io/v2/voices", params={"search": "Yasmin", "page_size": 50}, headers=h, timeout=30)
    for v in (r.json().get("voices", []) if r.status_code == 200 else []):
        if "yasmin" in v.get("name", "").lower():
            vid = v["voice_id"]; break
    if not vid:
        raise RuntimeError("voz Yasmin Alves não está em My Voices da ElevenLabs")
    mods = requests.get("https://api.elevenlabs.io/v1/models", headers=h, timeout=30).json()
    ids = [m.get("model_id", "") for m in mods] if isinstance(mods, list) else []
    modelo = next((m for m in ids if "v4" in m), None) or next((m for m in ids if m == "eleven_v3"), None) or "eleven_multilingual_v2"
    _VOZ.update(id=vid, modelo=modelo)
    return vid, modelo


def narrar(vid, texto, destino):
    chave = hashlib.sha1(texto.encode()).hexdigest()[:16]
    cache = f"cache/narr/{chave}.mp3"
    b = c.baixar_storage(cache)
    if b:
        destino.write_bytes(b); return
    voz, modelo = voz_eleven()
    for tentativa in range(10):  # vários vídeos narrando ao mesmo tempo passam do limite de pedidos simultâneos (429)
        r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voz}", params={"output_format": "mp3_44100_128"},
                          headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}, timeout=120,
                          json={"text": texto, "model_id": modelo, "language_code": "pt",
                                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}})
        if r.status_code != 429:
            break
        time.sleep(8 + random.random() * 25)
    if r.status_code != 200:
        raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:200]}")
    destino.write_bytes(r.content)
    c.subir(cache, destino, "audio/mpeg")


# --- auditoria das cenas H3 (Claude olha os quadros e diz até onde a cena está fiel)
AUD = """Você audita cenas de vídeo geradas por IA para anúncio. Compare os quadros com a FOTO DE REFERÊNCIA (o primeiro quadro real).
Reprove a partir do primeiro quadro em que aparecer: qualquer cabo ou plug tocando o produto; porta, botão, corda, tarraxa ou peça inventada ou sumida;
texto ou logo inventado/deformado; produto trocado por outro modelo, outra cor ou outro escudo; item duplicado; mão ou pessoa; suporte/objeto novo no quadro;
aresta deformada; zoom extremo; corte brusco para outra cena. Na dúvida, reprove a partir daquele quadro.
Responda só JSON: {"ok_ate": <segundos do último quadro ainda fiel, 0 se o primeiro já falha, 5.2 se tudo fiel>, "motivo": "curto, em português"}"""


def auditar_h3(vid, clipe, est, nome):
    tempos = [0.2, 1.0, 1.8, 2.6, 3.4, 4.2, 5.0]
    blocos = [{"type": "text", "text": f"Produto: {nome}. Foto de referência:"}, claude.img_bloco(est, lado=900)]
    for t in tempos:
        f = clipe.with_name(f"{clipe.stem}_{t}.jpg")
        c.run(["ffmpeg", "-v", "error", "-y", "-ss", t, "-i", clipe, "-frames:v", 1, "-vf", "scale=640:-1", f])
        if f.exists():
            blocos += [{"type": "text", "text": f"Quadro em {t}s:"}, claude.img_bloco(f, lado=800)]
    try:
        j, _ = claude.perguntar(vid, AUD, blocos, max_tokens=800, json_saida=True)
        return float(j.get("ok_ate", 0)), str(j.get("motivo", ""))[:200]
    except Exception:
        return 0.0, "auditoria sem resposta clara: cena trocada por movimento na foto"


def zoom_estudio(est, D, saida, k=0):
    MV = [("1.15+0.18*on/{n}", "iw*0.5-iw/zoom/2", "ih*(0.52-0.03*on/{n})-ih/zoom/2"),
          ("1.75", "iw*(0.36+0.22*on/{n})-iw/zoom/2", "ih*0.50-ih/zoom/2")]
    n = int(round(D * 24)); z, x, y = [e.format(n=n) for e in MV[k % 2]]
    vf = (f"scale=4320:7680:force_original_aspect_ratio=increase,crop=4320:7680,"
          f"zoompan=z='{z}':x='max(0,min(iw-iw/zoom,{x}))':y='max(0,min(ih-ih/zoom,{y}))':d={n}:s=1080x1920:fps=24,format=yuv420p")
    c.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-loop", 1, "-i", est, "-vf", vf, "-frames:v", n, "-c:v", "libx264", "-crf", 18, "-an", saida])


def mix_h3(orig, est, D, T, saida):
    """Trecho aprovado do H3 (câmera lenta até 1,3x) + zoom lento na foto de estúdio até completar D."""
    tmp = saida.with_suffix(""); tmp.mkdir(exist_ok=True)
    if T < 0.5:
        zoom_estudio(est, D, saida); return
    T = min(T, c.dur(orig))
    f = min(1.3, max(1.0, D / T)); a = T * f
    if D - a < 0.6:
        f = D / T; a = D
    c.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-t", f"{T:.3f}", "-i", orig, "-vf", f"scale=1080:1920,setsar=1,setpts={f:.4f}*PTS,fps=24", "-an", "-c:v", "libx264", "-crf", 18, tmp / "a.mp4"])
    partes = [tmp / "a.mp4"]
    R = D - a
    if R > 0.05:
        segs = [R] if R <= 4 else [R / 2, R - R / 2]
        for k, r in enumerate(segs):
            zoom_estudio(est, r, tmp / f"b{k}.mp4", k); partes.append(tmp / f"b{k}.mp4")
    (tmp / "l.txt").write_text("".join(f"file '{p}'\n" for p in partes))
    c.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", 0, "-i", tmp / "l.txt", "-c:v", "libx264", "-crf", 18, "-pix_fmt", "yuv420p", saida])


def produzir(vid):
    v = c.video(vid)
    rot = v["roteiro"]; nome = rot["nome"]; slug = rot["slug"]
    pasta = TRAB / str(vid); prod = pasta / "prod"
    for d in ("fotos", "narracao", "saida"):
        (prod / d).mkdir(parents=True, exist_ok=True)
    fotos = rot["_fotos"]; fotos_dir = pasta / "fotos"
    c.atualizar(vid, status="produzindo", etapa="baixando as fotos", erro=None)
    if not all((fotos_dir / f["arquivo"]).exists() for f in fotos):
        fotos_dir.mkdir(parents=True, exist_ok=True)
        for f in fotos:
            r = requests.get(f["origem"], headers=coleta.UA, timeout=60)
            im = Image.open(__import__("io").BytesIO(r.content))
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA"); fundo = Image.new("RGBA", im.size, (255, 255, 255, 255)); fundo.alpha_composite(im); im = fundo
            im.convert("RGB").save(fotos_dir / f["arquivo"], quality=94)
    # 1) estúdio e H3 (rodam enquanto fazemos o resto)
    c.atualizar(vid, etapa="foto de estúdio")
    est = estudio(vid, rot, fotos_dir, fotos, prod / "fotos")
    c.atualizar(vid, etapa="publicando o quadro para o H3")
    url = hospedar(vid, slug, est)
    cenas = rot["cenas"]; ks = [f"cena{i + 1}" for i in range(len(cenas))]
    # cenas H3 já pagas numa tentativa anterior: reaproveita o vídeo guardado ou a tarefa, sem pagar de novo
    antigas = c.video(vid).get("h3_tarefas") or {}
    tasks, guardadas, novas = {}, {}, 0
    for k, x in zip(ks, cenas):
        if x["tipo"] != "h3":
            continue
        b = c.baixar_storage(f"v/{vid}/{k}_h3orig.mp4")
        if b:
            guardadas[k] = b
        elif antigas.get(k):
            tasks[k] = antigas[k]
        else:
            tasks[k] = enviar_h3(vid, rot, x, url); novas += 1
            c.atualizar(vid, h3_tarefas={**antigas, **tasks})
    c.evento(vid, f"H3: {novas} cenas enviadas, {len(tasks) + len(guardadas) - novas} reaproveitadas")
    # 2) narração e durações
    c.atualizar(vid, etapa="narração")
    narr, cfg_cenas = {}, {}
    for i, (k, x) in enumerate(zip(ks, cenas)):
        mp3 = prod / "narracao" / f"{k}_01.mp3"
        narrar(vid, x["fala"], mp3)
        d = c.dur(mp3); ini = 0.1 if i == 0 else 0.2
        D = (ini + d + 1.4) if i == len(cenas) - 1 else max(5.0, ini + d + 0.5)
        narr[k] = [{"inicio": ini, "fala": x["fala"], "legenda": x["legenda"]}]
        cfg_cenas[k] = {"duracao": round(D, 2)}
    # 3) closes com movimento sobre as fotos reais
    c.atualizar(vid, etapa="closes com movimento")
    qn = 0
    for k, x in zip(ks, cenas):
        if x["tipo"] != "kb":
            continue
        pl = []
        for p in x["planos"]:
            qn += 1; q = prod / "fotos" / f"q{qn}.jpg"
            fazer_plano(fotos_dir, fotos, p, q, est); pl.append({"foto": f"fotos/q{qn}.jpg"})
        cfg_cenas[k]["planos"] = pl
    cfg = {"ratio": "9:16", "volume_ambiente": 0, "legenda_margem": 1150, "legenda_caixa": True, "nome": nome,
           "musica": {"arquivo": "musicas/cozy-coffee-andriih-pixabay.mp3", "volume": 0.12, "inicio": 0},
           "cenas": cfg_cenas, "narracao": narr}
    (prod / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1))
    c.run(["python3", AQUI / "kb_planos.py", prod], capture_output=True)
    # 4) H3: baixar, auditar e aproveitar só o trecho fiel
    c.atualizar(vid, etapa="conferindo as cenas do H3")
    aud = {}
    for k in [k for k in ks if k in tasks or k in guardadas]:
        orig = prod / "saida" / f"{k}_h3orig.mp4"
        D = cfg_cenas[k]["duracao"]
        ok = False
        if k in guardadas:
            orig.parent.mkdir(parents=True, exist_ok=True); orig.write_bytes(guardadas[k]); ok = True
        else:
            try:  # um problema numa cena do H3 não derruba o vídeo: ela vira movimento sobre a foto
                ok = esperar_h3(tasks[k], orig)
            except Exception as ex:
                c.evento(vid, f"{k}: H3 com problema ({type(ex).__name__}), uso a foto com movimento")
        if ok and k not in guardadas:
            try:
                c.subir(f"v/{vid}/{k}_h3orig.mp4", orig, "video/mp4")
            except Exception:
                pass
        if ok:
            T, motivo = auditar_h3(vid, orig, est, nome)
        else:
            T, motivo = 0.0, "o H3 não entregou a cena"
        aud[k] = {"ok_ate": T, "motivo": motivo}
        mix_h3(orig, est, D, T, prod / "saida" / f"{k}.mp4")
        c.evento(vid, f"{k}: H3 aproveitado até {T:.1f}s ({motivo})")
    c.atualizar(vid, auditoria=aud)
    # 5) áudio (narração + música) e acabamento no Remotion
    c.atualizar(vid, etapa="montando a narração")
    c.run(["python3", AQUI / "montar_narrado.py", prod], capture_output=True)
    audio = prod / "saida" / "audio.m4a"
    c.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", prod / "saida" / "final_narrado.mp4", "-vn", "-c:a", "copy", audio])
    c.atualizar(vid, etapa="acabamento (render vertical)")
    D = render(vid, rot, prod, ks)
    final = pasta / f"{nome}.mp4"
    w, h = c.tamanho_video(final)
    if (w, h) != (1080, 1920):
        raise RuntimeError(f"vídeo saiu {w}x{h}, esperado 1080x1920")
    capa = pasta / "capa.jpg"
    c.run(["ffmpeg", "-v", "error", "-y", "-ss", 0.05, "-i", final, "-frames:v", 1, "-vf", "scale=540:-1", capa])
    folha = pasta / "folha.jpg"
    c.run(["ffmpeg", "-v", "error", "-y", "-i", final, "-vf", "fps=1/4,scale=216:384,tile=7x2", "-frames:v", 1, folha])
    c.subir(f"v/{vid}/video.mp4", final, "video/mp4")
    c.subir(f"v/{vid}/capa.jpg", capa, "image/jpeg")
    c.subir(f"v/{vid}/folha.jpg", folha, "image/jpeg")
    c.atualizar(vid, status="pronto", etapa=None, video_path=f"v/{vid}/video.mp4", capa_path=f"v/{vid}/capa.jpg",
                folha_path=f"v/{vid}/folha.jpg", duracao=round(D, 2), pronto_em=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    c.evento(vid, f"pronto: {D:.1f}s, 1080x1920, custo US$ {c.custo_total(c.video(vid)['custo']):.2f}")


def render(vid, rot, prod, ks):
    import re as _re
    RC = RAIZ / "remotion"; pub = RC / "public" / f"v{vid}"
    shutil.rmtree(pub, ignore_errors=True); pub.mkdir(parents=True)
    cfg = json.loads((prod / "config.json").read_text())
    durs = [c.dur(prod / "saida" / f"{k}.mp4") for k in ks]; n = len(ks)
    st = [sum(durs[:i]) for i in range(n)]
    shutil.copy(prod / "saida" / "audio.m4a", pub / "audio.m4a"); D = round(c.dur(pub / "audio.m4a"), 2)
    for i, k in enumerate(ks):
        if i == n - 1:
            c.run(["ffmpeg", "-v", "error", "-y", "-i", prod / "saida" / f"{k}.mp4", "-vf", "tpad=stop_mode=clone:stop_duration=2", "-an", "-c:v", "libx264", "-crf", 18, pub / f"{k}.mp4"])
        else:
            shutil.copy(prod / "saida" / f"{k}.mp4", pub / f"{k}.mp4")
    cuts = [dict(id=k, source=f"v{vid}/{k}.mp4", in_seconds=st[i], out_seconds=(D if i == n - 1 else st[i] + durs[i]),
                 transition_in="cut" if i == 0 else "fade", transition_duration=0.4) for i, k in enumerate(ks)]
    capa = rot["capa"]
    ov = [dict(type="hero_title", position="top", in_seconds=0, out_seconds=durs[0] - 0.4, text=capa["titulo"], subtitle=capa["subtitulo"], accentColor=CORES[0], instant=True)]
    for i, x in enumerate(rot["cenas"][1:-1], 1):
        a = st[i]
        ov.append(dict(type="stat_reveal", position="top-left", in_seconds=a + 0.6, out_seconds=a + durs[i] - 0.2,
                       text=x["card"][0], subtitle=x["card"][1], accentColor=CORES[i % len(CORES)]))
    ov.append(dict(type="hero_title", position="top", in_seconds=st[-1] + 0.6, out_seconds=D, text=capa["titulo"],
                   subtitle="Salve nos favoritos", note="Siga a Ponto Musical para mais novidades", accentColor=CORES[0]))
    rel = (prod / "saida" / "relatorio_narrado.txt").read_text().splitlines()
    tl = [(float(m.group(1)), float(m.group(2))) for m in (_re.match(r"\s*([\d.]+)s\s+([\d.]+)s", l) for l in rel) if m]
    caps = []
    for (t0, du), k in zip(tl, ks):
        words = cfg["narracao"][k][0]["legenda"].split(); tot = sum(len(w) + 1 for w in words); acc = 0
        for j, w in enumerate(words):
            a = t0 + du * acc / tot; acc += len(w) + 1; b = t0 + du * acc / tot
            caps.append(dict(word=w, startMs=int(a * 1000), endMs=int(b * 1000), pageBreakAfter=(j == len(words) - 1)))
    props = dict(cuts=cuts, overlays=ov, captions=caps, audio=dict(narration=dict(src=f"v{vid}/audio.m4a", volume=1.0)),
                 verticalCaptions=True, captionBottom=220)
    pp = RC / f"props_{vid}.json"; pp.write_text(json.dumps(props, ensure_ascii=False))
    bruto = prod / "saida" / "render.mp4"
    c.run(["npx", "remotion", "render", "src/index.tsx", "Explainer", bruto, f"--props={pp}", "--width=1080", "--height=1920",
           "--concurrency=3", "--log=error"], cwd=RC)
    final = TRAB / str(vid) / f"{rot['nome']}.mp4"
    c.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", bruto, "-t", D, "-c:v", "libx264", "-crf", 21, "-preset", "veryfast",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", final])
    return D


# ---------------------------------------------------------------- saldo e limpeza
def checar_token():
    """Diz só a forma do token do GitHub (nunca o valor) e se ele publica no clips-ml-imagens."""
    t = os.environ.get("CLIPS_GITHUB_TOKEN", "")
    print(f"token GitHub: {len(t)} caracteres, {len(t.splitlines())} linha(s), começa com github_pat_: {t.startswith('github_pat_')}, "
          f"tem espaço: {' ' in t}, só ASCII: {t.isascii()}", flush=True)
    try:
        r = requests.get("https://api.github.com/repos/ncvcabofrio-arch/clips-ml-imagens", timeout=30,
                         headers={"Authorization": "Bearer " + t, "Accept": "application/vnd.github+json"})
        print("GitHub clips-ml-imagens:", r.status_code, (r.json().get("permissions") if r.ok else ""), flush=True)
    except Exception as ex:
        print("GitHub clips-ml-imagens: erro", type(ex).__name__, flush=True)


def saldo():
    d = {}
    tok = os.environ.get("APIYI_ACCESS_TOKEN", "")
    if tok:  # token pessoal (nap_..., permissão Profile · Read): saldo da conta; 500.000 de quota = US$ 1
        st = "?"
        try:
            r = requests.get(f"{APIYI}/api/user/self", headers={"Authorization": tok, "Accept": "application/json"}, timeout=30)
            st = r.status_code
            d["apiyi_saldo_usd"] = round(float((r.json().get("data") or {})["quota"]) / 500000, 2)
        except Exception:
            print("saldo APIYI: falhou, resposta", st, flush=True)
    try:
        ini = time.strftime("%Y-%m-01")
        r = requests.get(f"{APIYI}/v1/dashboard/billing/usage", params={"start_date": ini, "end_date": time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400))}, headers=apiyi_h(), timeout=30)
        d["apiyi_gasto_mes_usd"] = round(r.json().get("total_usage", 0) / 100, 2)
    except Exception:
        pass
    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}, timeout=30).json()
        d["eleven_restam"] = int(r.get("character_limit", 0)) - int(r.get("character_count", 0))
        d["eleven_limite"] = int(r.get("character_limit", 0))
        d["eleven_renova"] = r.get("next_character_count_reset_unix")
    except Exception:
        pass
    try:
        vs = c.sb("GET", "clips_videos", {"select": "custo,criado_em", "criado_em": f"gte.{time.strftime('%Y-%m-01')}"}) or []
        d["claude_gasto_mes_usd"] = round(sum(float((x.get("custo") or {}).get("claude", 0)) for x in vs), 2)
        d["videos_mes"] = len(vs)
    except Exception:
        pass
    try:  # o que não respondeu agora fica com o último valor lido
        ant = (c.sb("GET", "clips_saldo", {"id": "eq.1", "select": "dados"}) or [{}])[0].get("dados") or {}
        d = {**ant, **d}
    except Exception:
        pass
    c.sb("PATCH", "clips_saldo", {"id": "eq.1"}, {"dados": d, "atualizado_em": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    print("saldo atualizado:", ", ".join(d.keys()))


def limpar():
    """Descarte: vídeo e imagens 15 dias depois de prontos; registros com 60 dias."""
    lim15 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 15 * 86400))
    lim60 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60 * 86400))
    velhos = c.sb("GET", "clips_videos", {"select": "id,video_path,capa_path,folha_path", "pronto_em": f"lt.{lim15}", "video_path": "not.is.null"}) or []
    for x in velhos:
        c.apagar_storage(c.arquivos_do_video(x["id"]))
        c.atualizar(x["id"], video_path=None, capa_path=None, folha_path=None)
    for x in c.sb("GET", "clips_videos", {"select": "id", "criado_em": f"lt.{lim60}"}) or []:
        apagar(x["id"])
    print(f"limpeza: {len(velhos)} vídeos descartados")


def apagar(vid):
    """Apaga de vez: arquivos guardados, passo a passo e o registro."""
    arqs = c.arquivos_do_video(vid)
    if arqs:
        c.apagar_storage(arqs)
    c.sb("DELETE", "clips_eventos", {"video_id": f"eq.{vid}"})
    c.sb("DELETE", "clips_videos", {"id": f"eq.{vid}"})
    print(f"vídeo {vid} apagado ({len(arqs)} arquivos)", flush=True)


if __name__ == "__main__":
    acao = sys.argv[1]
    if acao == "saldo":
        checar_token()
    if acao == "conferir":  # baixa o vídeo pronto para o Claude conferir os quadros antes de entregar
        v = c.video(int(sys.argv[2])); d = Path("/tmp/conferir"); d.mkdir(parents=True, exist_ok=True)
        for k in ("video_path", "capa_path", "folha_path"):
            if v.get(k):
                (d / Path(v[k]).name).write_bytes(c.baixar_storage(v[k]) or b"")
        sys.exit(0)
    if acao in ("saldo", "limpar"):
        globals()[acao](); sys.exit(0)
    vid = int(sys.argv[2])
    try:
        if acao == "apagar":
            apagar(vid); sys.exit(0)
        {"analisar": analisar, "produzir": produzir}[acao](vid)
    except Exception as e:
        traceback.print_exc()
        c.atualizar(vid, status="erro", etapa=None, erro=str(e)[:500])
        c.evento(vid, f"erro: {str(e)[:300]}")
        sys.exit(1)
    finally:
        try:
            saldo()
        except Exception:
            pass
