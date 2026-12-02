#!/usr/bin/env python3
"""
Monta o video narrado (gratis, so ffmpeg):

    python3 montar_narrado.py produtos/bike

Usa as partes que existirem em saida/ (parte1, parte2), a narracao em
narracao/<parte>_NN.(aiff|mp3|wav) e o bloco "narracao" do config.json:
    "narracao": {"parte1": [{"inicio": 0.2, "fala": "...", "legenda": "..."}], ...}

O som original do video fica baixinho como ambiente; a narracao vai por cima;
a legenda aparece exatamente enquanto cada frase e narrada.
Gera saida/final_narrado.mp4 e saida/relatorio_narrado.txt.
"""
import json
import subprocess
import sys
import textwrap
from pathlib import Path

PASTA = Path(__file__).resolve().parent
W, H = 1080, 1920
CORTE_INICIO_P2 = 2 / 24
VOLUME_AMBIENTE = 0.12
ACELERA_MAX = 1.18


def run(args, **kw):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kw)


def duracao(arq):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(arq)])
    return float(r.stdout.strip())


def t_ass(s):
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def t_srt(s):
    ms = int(round(s * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def achar_audio(pasta, nome):
    """Se houver mais de uma versao (ex.: .aiff do Mac e .mp3 da ElevenLabs), usa a mais recente."""
    achados = [pasta / f"{nome}{ext}" for ext in (".aiff", ".wav", ".mp3", ".m4a")]
    achados = [p for p in achados if p.exists()]
    return max(achados, key=lambda p: p.stat().st_mtime) if achados else None


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    prod = (PASTA / sys.argv[1]).resolve()
    cfg = json.loads((prod / "config.json").read_text(encoding="utf-8"))
    saida, narr_dir = prod / "saida", prod / "narracao"
    narr = cfg.get("narracao", {})
    vol_amb = float(cfg.get("volume_ambiente", VOLUME_AMBIENTE))

    ordem = list(cfg["cenas"].keys()) if cfg.get("cenas") else ["parte1", "parte2"]
    partes = [p for p in ordem if (saida / f"{p}.mp4").exists()]
    if not partes:
        sys.exit("[ERRO] Nenhuma parte em saida/.")
    offs, cortes, cursor = {}, {}, 0.0
    for p in partes:
        corte = CORTE_INICIO_P2 if p == "parte2" and "parte1" in partes else 0.0
        offs[p], cortes[p] = cursor, corte
        cursor += duracao(saida / f"{p}.mp4") - corte
    total = cursor

    # narracao: posicao, aceleracao e legenda de cada frase
    clipes, rel = [], []
    for p in partes:
        frases = narr.get(p, [])
        dur_parte = duracao(saida / f"{p}.mp4") - cortes[p]
        for i, f in enumerate(frases, 1):
            a = achar_audio(narr_dir, f"{p}_{i:02d}")
            if not a:
                sys.exit(f"[ERRO] Falta o audio {p}_{i:02d} em {narr_dir}. Gere a narracao na ElevenLabs (voz Yasmin Alves) e salve em narracao/<cena>_01.mp3.")
            ini = float(f["inicio"])
            prox = float(frases[i]["inicio"]) if i < len(frases) else dur_parte
            vaga = max(prox - ini - 0.12, 0.5)
            d = duracao(a)
            ultima = p == partes[-1] and i == len(frases)
            # a ultima frase quase nao acelera: e melhor segurar o ultimo quadro do que correr no fechamento
            tempo = min(max(d / vaga, 1.0), 1.06 if ultima else ACELERA_MAX)
            fala_dur = d / tempo
            t0 = offs[p] + ini
            clipes.append((a, t0, tempo, fala_dur, f.get("legenda", f["fala"])))
            aviso = "  <- frase longa para a cena" if d / ACELERA_MAX > vaga + 0.05 else ""
            rel.append(f"{t0:6.2f}s  {fala_dur:4.2f}s (vaga {vaga:4.2f}s, x{tempo:.2f})  {f['fala']}{aviso}")

    # se a ultima fala passar do fim, segura o ultimo quadro
    fim_fala = max((t0 + fd for _, t0, _, fd, _ in clipes), default=0) + 0.35
    extra = max(0.0, fim_fala - total)
    total += extra

    # legendas
    ass_ev, srt = [], []
    for k, (_, t0, _, fd, leg) in enumerate(clipes, 1):
        a, b = max(t0 - 0.05, 0), min(t0 + fd + 0.2, total)
        if k < len(clipes):
            b = min(b, clipes[k][1] - 0.05)
        linhas = textwrap.wrap(leg, 30) or [leg]
        ass_ev.append(f"Dialogue: 0,{t_ass(a)},{t_ass(b)},Leg,,0,0,0,," + r"\N".join(linhas))
        srt.append(f"{k}\n{t_srt(a)} --> {t_srt(b)}\n" + "\n".join(linhas) + "\n")
    ass_f = saida / "legendas_narrado.ass"
    margem = int(cfg.get("legenda_margem", 520))
    if cfg.get("legenda_caixa"):  # caixa escura translucida atras do texto (fundo claro, ex. estudio branco)
        estilo_leg = f"Style: Leg,DejaVu Sans,58,&H00FFFFFF,&H00FFFFFF,&H70000000,&H70000000,1,0,0,0,100,100,0,0,3,14,0,2,90,90,{margem},1"
    else:
        estilo_leg = f"Style: Leg,DejaVu Sans,62,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,5,1,2,80,80,{margem},1"
    ass_f.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{estilo_leg}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ass_ev) + "\n", encoding="utf-8")
    (saida / "legendas_narrado.srt").write_text("\n".join(srt), encoding="utf-8")

    # filtro: video ampliado + ambiente baixo + narracao posicionada
    entradas, fc = [], []
    escala = f"scale={W}:{H}:flags=lanczos,unsharp=5:5:0.4,setsar=1"
    for j, p in enumerate(partes):
        if cortes[p]:
            entradas += ["-ss", f"{cortes[p]}"]
        entradas += ["-i", str(saida / f"{p}.mp4")]
        ultimo = j == len(partes) - 1 and extra > 0
        pad_v = f",tpad=stop_mode=clone:stop={int(round(extra * 24)) + 1}" if ultimo else ""
        pad_a = f",apad=pad_dur={extra:.3f}" if ultimo else ""
        fc.append(f"[{j}:v]{escala}{pad_v}[v{j}]")
        tem_audio = run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                         "-of", "csv=p=0", str(saida / f"{p}.mp4")]).stdout.strip()
        if tem_audio:
            fc.append(f"[{j}:a]aresample=48000,volume={vol_amb}{pad_a}[a{j}]")
        else:  # cena cortada/recortada sem trilha: gera silencio do mesmo tamanho
            d = duracao(saida / f"{p}.mp4") - cortes[p]
            fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d:.3f}{pad_a}[a{j}]")
    n = len(partes)
    fc.append("".join(f"[v{j}][a{j}]" for j in range(n)) + f"concat=n={n}:v=1:a=1[vc][amb]")
    vozes = []
    for k, (arq, t0, tempo, _, _) in enumerate(clipes):
        idx = n + k
        entradas += ["-i", str(arq)]
        ms = int(t0 * 1000)
        fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atempo={tempo:.3f},adelay={ms}|{ms}[n{k}]")
        vozes.append(f"[n{k}]")
    if len(vozes) > 1:
        fc.append("".join(vozes) + f"amix=inputs={len(vozes)}:duration=longest:normalize=0[voz]")
    else:
        fc.append(f"{vozes[0]}anull[voz]")
    mix = ["[amb]"]

    # musica de fundo continua (opcional), abaixando sozinha quando a narracao fala
    mus = cfg.get("musica") or {}
    arq_mus = mus.get("arquivo")
    if arq_mus:
        caminho = (prod / arq_mus) if (prod / arq_mus).exists() else (PASTA / arq_mus)
        if not caminho.exists():
            sys.exit(f"[ERRO] Musica nao encontrada: {arq_mus}")
        im = n + len(clipes)
        entradas += ["-stream_loop", "-1", "-ss", f"{float(mus.get('inicio', 0))}", "-i", str(caminho)]
        vol = float(mus.get("volume", 0.25))
        fc.append(f"[{im}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
                  f"volume={vol},afade=t=in:d=0.8,afade=t=out:st={max(total - 1.5, 0):.2f}:d=1.5[mus]")
        fc.append("[voz]asplit=2[vz][vk]")
        fc.append("[mus][vk]sidechaincompress=threshold=0.02:ratio=6:attack=30:release=450[musd]")
        mix += ["[musd]", "[vz]"]
    else:
        mix.append("[voz]")
    fc.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0,"
              f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=out:st={max(total - 0.3, 0):.2f}:d=0.3[aout]")
    fc.append(f"[vc]ass={ass_f.name}[vout]")
    final = saida / "final_narrado.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", *entradas, "-filter_complex", ";".join(fc),
         "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-crf", "18", "-preset", "medium",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
         "-movflags", "+faststart", final.name], cwd=saida)

    rel = [f"Duracao: {duracao(final):.2f}s, {W}x{H}, partes: {', '.join(partes)}"
           + (f" (ultimo quadro segurado +{extra:.2f}s)" if extra else ""), "",
           "Narracao (inicio, duracao, vaga no roteiro, aceleracao):"] + rel
    (saida / "relatorio_narrado.txt").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel))
    print(f"\nPronto: {final}")


if __name__ == "__main__":
    main()
