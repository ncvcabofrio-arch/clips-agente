"""Chamada à API da Anthropic com contagem de custo por vídeo."""
import base64, io, os, time
import requests
from PIL import Image
import comum as c

API = "https://api.anthropic.com/v1/messages"


def img_bloco(caminho_ou_pil, lado=1568, qualidade=85):
    im = caminho_ou_pil if isinstance(caminho_ou_pil, Image.Image) else Image.open(caminho_ou_pil)
    im = im.convert("RGB")
    im.thumbnail((lado, lado))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=qualidade)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(b.getvalue()).decode()}}


def perguntar(vid, sistema, conteudo, max_tokens=8000, modelo=None, rotulo="claude", json_saida=False):
    """json_saida=True: a resposta vem por uma ferramenta obrigatória, já como objeto (sem erro de aspas no JSON)."""
    modelo = modelo or c.CLAUDE_MODELO
    corpo = {"model": modelo, "max_tokens": max_tokens, "system": sistema,
             "messages": [{"role": "user", "content": conteudo}]}
    if json_saida:
        corpo["tools"] = [{"name": "entregar", "description": "Entrega a resposta final no formato JSON pedido nas instruções.",
                           "input_schema": {"type": "object", "additionalProperties": True}}]
        corpo["tool_choice"] = {"type": "auto"}
        corpo["system"] = sistema + "\n\nEntregue a resposta SOMENTE chamando a ferramenta `entregar` com o objeto JSON completo."
    h = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"}
    for tentativa in range(4):
        r = requests.post(API, json=corpo, headers=h, timeout=600)
        if r.status_code in (429, 500, 502, 503, 529):
            time.sleep(15 * (tentativa + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Claude {r.status_code}: {r.text[:300]}")
        d = r.json()
        u = d.get("usage", {})
        pin, pout = c.CLAUDE_PRECO.get(modelo, (3.0, 15.0))
        ent = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        custo = ent * pin / 1e6 + u.get("output_tokens", 0) * pout / 1e6
        if vid:
            c.somar_custo(vid, "claude", custo)
        if json_saida:
            obj = next((b.get("input") for b in d.get("content", []) if b.get("type") == "tool_use"), None)
            if isinstance(obj, dict) and obj:
                return obj, custo
            txt = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
            try:
                return c.json_do_texto(txt), custo
            except Exception:
                raise RuntimeError(f"Claude não entregou o JSON (stop={d.get('stop_reason')})")
        texto = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        return texto, custo
    raise RuntimeError("Claude indisponível depois de 4 tentativas")
