"""Coleta do anúncio no Mercado Livre (API) e da página do fabricante, e download das fotos."""
import html, io, re, time, unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
import requests
from PIL import Image, ImageDraw, ImageFont
import comum as c

ML = "https://api.mercadolibre.com"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "pt-BR,pt;q=0.9"}


def item_id(url):
    URL_ATUAL[0] = url
    m = re.search(r"/p/(MLB\d{6,})", url)
    if m and not re.search(r"item_id(?:%3A|:)MLB|[?&]wid=MLB", url):  # página de catálogo sem anúncio escolhido
        return item_do_produto(m.group(1), "catalog_product_id")
    for pad in [r"item_id(?:%3A|:)(MLB\d{6,})", r"[?&]wid=(MLB\d{6,})", r"(MLB)-?(\d{6,})(?!\d)"]:
        m = re.search(pad, url.replace("MLBU", "_U_"))
        if m:
            return m.group(1) if len(m.groups()) == 1 else m.group(1) + m.group(2)
    m = re.search(r"MLBU-?(\d{6,})", url)
    if m:  # página de produto (/up/MLBU...): acha o anúncio da loja com esse produto
        return item_do_produto("MLBU" + m.group(1), "user_product_id")
    raise ValueError("link do ML sem o código do anúncio (MLB ou MLBU)")


URL_ATUAL = [""]


def _norm(t):
    t = unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", t)


def item_pelo_titulo(url):
    """Reserva: as palavras do link (/mesa-de-som-behringer-xair-xr16/up/...) contra os títulos dos anúncios da loja.
    O link perde acento e pontuação (X-air → xair, 127/220v → 127220v), então compara sem eles."""
    m = re.search(r"mercadoli[vb]re\.com\.br/([a-z0-9-]{8,})/(?:up|p)/", url)
    if not m:
        return None
    palavras = [w for w in m.group(1).split("-") if len(w) > 1]
    chaves = sorted([w for w in palavras if re.search(r"\d", w) and re.search(r"[a-z]", w)], key=len, reverse=True) or \
        sorted(palavras, key=len, reverse=True)
    rows = []
    for k in chaves[:3]:  # o modelo (xr16, le50c, dxt12) acha os candidatos
        try:
            rows += c.sb("GET", "anuncios_info", {"select": "item_id,titulo,status", "status": "in.(active,paused)",
                                                  "titulo": f"ilike.*{k}*", "limit": "50"}) or []
        except Exception:
            pass
    melhor, nota = None, 0.0
    for r in rows:
        t = _norm(r["titulo"])
        n = sum(1 for w in palavras if _norm(w) in t) / len(palavras) + (0.01 if r.get("status") == "active" else 0)
        if n > nota:
            melhor, nota = r, n
    if melhor and nota >= 0.6:
        print(f"anúncio achado pelo título do link ({nota:.0%} das palavras)", flush=True)
        return melhor["item_id"]
    return None


def item_do_produto(up, campo):
    """Anúncio de uma das nossas contas ligado ao produto (user product MLBU ou catálogo /p/MLB), o ativo primeiro."""
    try:
        rows = c.sb("GET", "contas", {"select": "seller_id,access_token,access_expira_em", "access_token": "not.is.null"}) or []
    except Exception:
        rows = []
    agora = datetime.now(timezone.utc)
    for r in rows:
        try:
            if datetime.fromisoformat(r["access_expira_em"].replace("Z", "+00:00")) <= agora:
                continue
            h = {"Authorization": "Bearer " + r["access_token"]}
            rr = requests.get(f"{ML}/users/{r['seller_id']}/items/search", params={campo: up}, headers=h, timeout=30)
            ids = rr.json().get("results") or [] if rr.ok else []
            if not rr.ok:
                print(f"busca {campo} na conta {str(r['seller_id'])[-4:]}: {rr.status_code} {rr.text[:100]!r}", flush=True)
            if ids:
                ok = []
                try:  # prefere o ativo; se a consulta de status falhar, serve o primeiro
                    ativos = requests.get(f"{ML}/items", params={"ids": ",".join(ids[:20]), "attributes": "id,status"}, headers=h, timeout=30).json()
                    if isinstance(ativos, list):
                        ok = [x["body"]["id"] for x in ativos if isinstance(x, dict) and (x.get("body") or {}).get("status") == "active"]
                except Exception:
                    pass
                return (ok or ids)[0]
        except Exception as ex:
            print("busca do produto: erro", type(ex).__name__, flush=True)
            continue
    achado = item_pelo_titulo(URL_ATUAL[0])
    if achado:
        return achado
    raise ValueError(f"o produto {up} não tem anúncio nas contas da loja: cole o link do anúncio da Ponto Musical")


def tokens_ml(iid):
    """access_tokens ainda válidos guardados pelos robôs (não renova, para não girar o refresh).
    O ML só abre /items e /reviews para a conta dona do anúncio: a dona vem primeiro."""
    try:
        rows = c.sb("GET", "contas", {"select": "seller_id,access_token,access_expira_em", "access_token": "not.is.null"}) or []
    except Exception:
        return []
    dono = None
    try:
        r = c.sb("GET", "anuncios_info", {"select": "seller_id", "item_id": f"eq.{iid}", "limit": "1"}) or []
        dono = str(r[0]["seller_id"]) if r else None
    except Exception:
        pass
    agora = datetime.now(timezone.utc)
    ok = []
    for r in rows:
        try:
            if datetime.fromisoformat(r["access_expira_em"].replace("Z", "+00:00")) > agora:
                ok.append((str(r.get("seller_id")) != dono, r["access_token"]))
        except Exception:
            pass
    return [t for _, t in sorted(ok, key=lambda x: x[0])]


def ml_get(caminho, toks, params=None):
    st = []
    for tok in list(toks) + [None]:
        h = {"Authorization": "Bearer " + tok} if tok else {}
        for _ in range(2):
            r = requests.get(ML + caminho, params=params, headers=h, timeout=30)
            if r.status_code == 200:
                return r.json()
            st.append(f"{r.status_code}{'+tok' if h else ''}")
            if r.status_code in (401, 403, 404):
                break
            time.sleep(2)
    print(f"ML {caminho.split('/')[1]} falhou: {' '.join(st)}", flush=True)
    return None


def outros_anuncios(iid, titulo, maximo=4):
    """Outros anúncios ativos/pausados da loja com o mesmo modelo no título (ex.: dxt12, xr16)."""
    chaves = sorted({w for w in re.findall(r"[a-z0-9]+", _norm_espaco(titulo)) if re.search(r"\d", w) and re.search(r"[a-z]", w) and len(w) >= 3
              and not re.fullmatch(r"\d+(w|v|vm|mm|cm|m|pol|hz|khz|db|ch|x)", w)},
                    key=len, reverse=True)
    if not chaves:
        return []
    try:
        rows = c.sb("GET", "anuncios_info", {"select": "item_id,status", "status": "in.(active,paused)",
                                             "titulo": f"ilike.*{chaves[0]}*", "item_id": f"neq.{iid}", "limit": "20"}) or []
    except Exception:
        return []
    rows.sort(key=lambda r: r.get("status") != "active")
    return [r["item_id"] for r in rows[:maximo]]


def _norm_espaco(t):
    return unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()


def anuncio(url):
    iid = item_id(url)
    tok = tokens_ml(iid)
    it = ml_get(f"/items/{iid}", tok) or {}
    desc = (ml_get(f"/items/{iid}/description", tok) or {}).get("plain_text", "")
    perg = ml_get("/questions/search", tok, {"item": iid, "limit": 50, "sort_fields": "date_created", "sort_types": "DESC"}) or {}
    rev = ml_get(f"/reviews/item/{iid}", tok, {"limit": 50}) or {}
    attrs = [f"{a.get('name')}: {a.get('value_name')}" for a in it.get("attributes", []) if a.get("value_name")]
    perguntas = [{"p": q.get("text", ""), "r": (q.get("answer") or {}).get("text", "")} for q in perg.get("questions", [])][:40]
    aval = [{"nota": x.get("rate"), "texto": (x.get("content") or "")[:400]} for x in rev.get("reviews", [])][:50]
    ids = [p["id"] for p in it.get("pictures", []) if p.get("id")]
    if len(ids) < 6:  # poucas fotos: junta as de outros anúncios da loja do mesmo modelo
        for outro in outros_anuncios(iid, it.get("title", "")):
            for p in (ml_get(f"/items/{outro}", tok) or {}).get("pictures", []):
                if p.get("id") and p["id"] not in ids:
                    ids.append(p["id"])
            if len(ids) >= 12:
                break
    fotos = [f"https://http2.mlstatic.com/D_NQ_NP_2X_{i}-F.webp" for i in ids]
    return {"id": iid, "titulo": it.get("title", ""), "atributos": attrs, "descricao": desc[:6000],
            "perguntas": perguntas, "avaliacoes": aval,
            "nota_media": (rev.get("rating_average") if rev else None), "total_avaliacoes": (rev.get("paging") or {}).get("total"),
            "fotos": fotos, "permalink": it.get("permalink", url)}


def fabricante(url):
    if not url:
        return {"texto": "", "fotos": []}
    if re.search(r"mercadoli[vb]re\.com\.br|MLBU?-?\d", url):  # colaram outro anúncio do ML no lugar do site da marca
        try:
            o = anuncio(url)
            return {"texto": (o.get("descricao") or "")[:8000], "fotos": o.get("fotos", [])}
        except Exception:
            return {"texto": "", "fotos": []}
    try:
        r = requests.get(url, headers=UA, timeout=30)
        h = r.text
    except Exception:
        return {"texto": "", "fotos": []}
    corpo = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", h)
    texto = html.unescape(re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", corpo))).strip()
    urls = []
    for pad in [r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', r'(?:data-zoom-image|data-large|data-src|data-original|href|src)=["\']([^"\']+\.(?:jpe?g|png|webp)[^"\']*)["\']']:
        urls += re.findall(pad, h, re.I)
    for ss in re.findall(r'srcset=["\']([^"\']+)["\']', h, re.I):
        partes = [p.strip().split(" ")[0] for p in ss.split(",") if p.strip()]
        if partes:
            urls.append(partes[-1])
    vistos, fotos = set(), []
    for u in urls:
        u = urljoin(url, html.unescape(u))
        if re.search(r"logo|icon|sprite|banner|whats|pagamento|selo|flag|avatar|placeholder", u, re.I):
            continue
        if u not in vistos:
            vistos.add(u)
            fotos.append(u)
    return {"texto": texto[:8000], "fotos": fotos[:40]}


def baixar_fotos(urls, pasta: Path, prefixo, limite=14, minimo=600):
    """Baixa e achata em fundo branco; descarta imagens pequenas (ícones, miniaturas)."""
    pasta.mkdir(parents=True, exist_ok=True)
    salvas = []
    for u in urls:
        if len(salvas) >= limite:
            break
        try:
            r = requests.get(u, headers=UA, timeout=40)
            if r.status_code != 200 or len(r.content) < 8000:
                continue
            im = Image.open(io.BytesIO(r.content))
            # produto comprido (rack 1U, teclado, piano) tem foto larga e baixa: vale o lado MAIOR
            if max(im.size) < minimo or min(im.size) < 120:
                continue
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                fundo = Image.new("RGBA", im.size, (255, 255, 255, 255))
                fundo.alpha_composite(im)
                im = fundo
            f = pasta / f"{prefixo}{len(salvas) + 1:02d}.jpg"
            im.convert("RGB").save(f, quality=94)
            salvas.append({"arquivo": f.name, "origem": u, "w": im.size[0], "h": im.size[1]})
        except Exception:
            continue
    return salvas


def folha_numerada(pasta: Path, fotos, saida: Path, lado=330, cols=5):
    """Monta uma folha com todas as fotos numeradas, para o agente escolher pelo número."""
    linhas = (len(fotos) + cols - 1) // cols
    F = Image.new("RGB", (cols * lado, linhas * (lado + 34)), "white")
    d = ImageDraw.Draw(F)
    try:
        fonte = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 26)
    except Exception:
        fonte = ImageFont.load_default()
    for i, f in enumerate(fotos):
        im = Image.open(pasta / f["arquivo"]).convert("RGB")
        im.thumbnail((lado - 10, lado - 10))
        x, y = (i % cols) * lado, (i // cols) * (lado + 34)
        F.paste(im, (x + (lado - im.width) // 2, y + 34 + (lado - im.height) // 2))
        d.rectangle([x + 4, y + 2, x + 70, y + 32], fill="#d9232b")
        d.text((x + 10, y + 3), str(i + 1), fill="white", font=fonte)
    F.save(saida, quality=88)
    return saida
