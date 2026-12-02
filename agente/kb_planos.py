#!/usr/bin/env python3
"""Closes dinamicos sobre a FOTO REAL (gratis, 100% fiel): cada cena com "planos" vira 1-3 planos curtos
com movimentos diferentes (deslize, aproximacao, afastamento), corte seco entre eles e um brilho de luz passando.
    python3 kb_planos.py produtos/<p>"""
import json, subprocess, sys, os
from pathlib import Path
from PIL import Image, ImageFilter, ImageDraw
PASTA=Path(__file__).resolve().parent; prod=(PASTA/sys.argv[1]).resolve()
cfg=json.loads((prod/"config.json").read_text()); saida=prod/"saida"; saida.mkdir(exist_ok=True)
brilho=PASTA/"acabamento"/"brilho.png"
if not brilho.exists():
    W,H=3240,1920; im=Image.new('L',(W,H),0); d=ImageDraw.Draw(im)
    d.polygon([(1500,0),(1740,0),(1540,H),(1300,H)],fill=70); im=im.filter(ImageFilter.GaussianBlur(90))
    rgba=Image.new('RGBA',(W,H),(255,255,255,0)); rgba.putalpha(im); rgba.save(brilho)
MOVS=[("1.30+0.15*on/{n}","iw*(0.44+0.10*on/{n})-iw/zoom/2","ih*0.52-ih/zoom/2"),   # aproxima deslizando p/ direita
      ("1.50-0.15*on/{n}","iw*(0.56-0.10*on/{n})-iw/zoom/2","ih*0.52-ih/zoom/2"),   # afasta deslizando p/ esquerda
      ("1.25+0.18*on/{n}","iw*0.5-iw/zoom/2","ih*(0.55-0.05*on/{n})-ih/zoom/2")]     # aproxima subindo
k=0
for c,v in cfg["cenas"].items():
    pl=v.get("planos")
    if not pl: continue
    dur=float(v["duracao"]); partes=[]
    for j,p in enumerate(pl):
        t=dur/len(pl); n=int(round(24*t)); z,x,y=[s.format(n=n) for s in MOVS[(k+j)%3]]
        out=Path("/tmp")/f"kb_{prod.name}_{c}_{j}.mp4"
        vf=(f"scale=4320:7680:force_original_aspect_ratio=increase,crop=4320:7680,"
            f"zoompan=z='{z}':x='max(0,min(iw-iw/zoom,{x}))':y='max(0,min(ih-ih/zoom,{y}))':d={n}:s=1080x1920:fps=24,format=yuv420p")
        subprocess.run(["ffmpeg","-v","error","-y","-loop","1","-i",str(prod/p["foto"]),"-vf",vf,"-frames:v",str(n),"-c:v","libx264","-crf","16","-an",str(out)],check=True)
        partes.append(out)
    k+=1
    lst=Path("/tmp")/f"kb_{prod.name}_{c}.txt"; lst.write_text("".join(f"file '{p}'\n" for p in partes))
    base=Path("/tmp")/f"kb_{prod.name}_{c}_base.mp4"
    subprocess.run(["ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",str(lst),"-c","copy",str(base)],check=True)
    subprocess.run(["ffmpeg","-v","error","-y","-i",str(base),"-loop","1","-i",str(brilho),"-filter_complex",
        f"[1]format=rgba[b];[0][b]overlay=x='-2160+2700*t/{dur}':y=0:shortest=1,format=yuv420p","-t",str(dur),"-c:v","libx264","-crf","16","-an",str(saida/f"{c}.mp4")],check=True)
    for p in partes+[lst,base]: os.remove(p)
    print(c,"planos ok",len(pl))
