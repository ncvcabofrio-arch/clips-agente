"""Utilidades do agente de clips: Supabase (tabelas e arquivos), registro de eventos, custo e comandos.
Nunca imprime chaves nem dados de cliente: o repositório é público e os logs também."""
import json, os, subprocess, time
from pathlib import Path
import requests

for _k in ("SUPABASE_URL", "SUPABASE_KEY", "ANTHROPIC_API_KEY", "APIYI_API_KEY", "ELEVENLABS_API_KEY", "CLIPS_GITHUB_TOKEN", "APIYI_ACCESS_TOKEN"):
    if _k in os.environ:  # chave colada com quebra de linha ou espaço no fim
        os.environ[_k] = os.environ[_k].strip()
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_KEY", "")
H = {"apikey": SB_KEY, "Authorization": "Bearer " + SB_KEY}
BUCKET = "clips"
TETO_USD = float(os.environ.get("CLIPS_TETO_USD", "1.0"))
# preços (US$) — conferir de tempos em tempos
PRECO = {"estudio": 0.09, "h3_5s": 0.15}
CLAUDE_MODELO = os.environ.get("CLIPS_MODELO", "claude-sonnet-5-5")
CLAUDE_PRECO = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}


def sb(metodo, tabela, params=None, dados=None, extra=None):
    h = {**H, "Content-Type": "application/json", "Prefer": "return=representation"}
    if extra:
        h.update(extra)
    r = requests.request(metodo, f"{SB_URL}/rest/v1/{tabela}", params=params, json=dados, headers=h, timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(f"Supabase {metodo} {tabela}: {r.status_code} {r.text[:200]}")
    return r.json() if r.text else None


def video(vid):
    r = sb("GET", "clips_videos", {"id": f"eq.{vid}", "select": "*"})
    if not r:
        raise SystemExit(f"video {vid} nao existe")
    return r[0]


def atualizar(vid, **campos):
    campos["atualizado_em"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    sb("PATCH", "clips_videos", {"id": f"eq.{vid}"}, campos)


def evento(vid, msg):
    print(f"[{vid}] {msg}", flush=True)
    try:
        sb("POST", "clips_eventos", dados={"video_id": vid, "msg": msg[:500]})
    except Exception as e:  # registro nunca derruba o trabalho
        print("  (nao registrou evento:", str(e)[:80], ")")


def somar_custo(vid, chave, valor):
    v = video(vid)
    c = dict(v.get("custo") or {})
    c[chave] = round(float(c.get(chave, 0)) + float(valor), 4)
    atualizar(vid, custo=c)
    return c


def custo_total(c):
    return round(sum(float(x) for x in (c or {}).values()), 3)


def subir(caminho_storage, arquivo: Path, tipo):
    r = requests.post(f"{SB_URL}/storage/v1/object/{BUCKET}/{caminho_storage}", data=arquivo.read_bytes(),
                      headers={**H, "Content-Type": tipo, "x-upsert": "true"}, timeout=300)
    if r.status_code >= 300:
        raise RuntimeError(f"upload {caminho_storage}: {r.status_code} {r.text[:200]}")
    return caminho_storage


def baixar_storage(caminho_storage):
    r = requests.get(f"{SB_URL}/storage/v1/object/{BUCKET}/{caminho_storage}", headers=H, timeout=120)
    return r.content if r.status_code == 200 else None


def arquivos_do_video(vid):
    """Todos os arquivos guardados do vídeo (pasta v/<id>/)."""
    r = requests.post(f"{SB_URL}/storage/v1/object/list/{BUCKET}", json={"prefix": f"v/{vid}/", "limit": 1000},
                      headers=H, timeout=60)
    return [f"v/{vid}/{o['name']}" for o in (r.json() if r.ok else []) if o.get("id")]


def apagar_storage(caminhos):
    if not caminhos:
        return
    requests.delete(f"{SB_URL}/storage/v1/object/{BUCKET}", json={"prefixes": caminhos}, headers=H, timeout=60)


def run(args, **kw):
    checar = kw.pop("check", True)
    r = subprocess.run([str(a) for a in args], **kw)
    if checar and r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace") if isinstance(r.stderr, bytes) else (r.stderr or "")
        out = r.stdout.decode("utf-8", "replace") if isinstance(r.stdout, bytes) else (r.stdout or "")
        raise RuntimeError(f"{Path(str(args[1] if args[0] in ('python3', 'npx') else args[0])).name} falhou: {(err or out)[-400:]}")
    return r


def dur(arq):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(arq)]))


def tamanho_video(arq):
    s = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(arq)]).decode().strip()
    w, h = s.split(",")[:2]
    return int(w), int(h)


def json_do_texto(t):
    """Pega o primeiro objeto JSON de uma resposta (com ou sem ```json)."""
    if "```" in t:
        partes = t.split("```")
        for p in partes[1::2]:
            p = p[4:] if p.startswith("json") else p
            try:
                return json.loads(p)
            except Exception:
                pass
    i, j = t.find("{"), t.rfind("}")
    return json.loads(t[i:j + 1])
