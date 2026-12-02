"""Monta quadro 9:16 (1536x2752) a partir de fotos de fundo branco: recorta o produto e centraliza na faixa do meio.
    python3 compor_branco.py saida.jpg foto1 [foto2 ...] [--alt 0.36]"""
import sys, numpy as np
from PIL import Image, ImageFilter
args=[a for a in sys.argv[1:] if not a.startswith('--')]; alt=0.36
for a in sys.argv[1:]:
    if a.startswith('--alt'): alt=float(a.split('=')[1])
out,fotos=args[0],args[1:]
W,H=1536,2752
def recorte(f):
    im=Image.open(f).convert('RGB'); a=np.asarray(im).astype(int)
    bg=np.median(np.concatenate([a[:20].reshape(-1,3),a[-20:].reshape(-1,3),a[:,:20].reshape(-1,3),a[:,-20:].reshape(-1,3)]),axis=0)
    m=(np.abs(a-bg).sum(2)>40)
    ys,xs=np.where(m); y0,y1=np.percentile(ys,[0.3,99.7]).astype(int); x0,x1=np.percentile(xs,[0.3,99.7]).astype(int)
    py,px=int((y1-y0)*0.08)+10,int((x1-x0)*0.08)+10
    box=(max(0,x0-px),max(0,y0-py),min(im.width,x1+px),min(im.height,y1+py))
    return im.crop(box),bg
crs=[recorte(f) for f in fotos]
bg=tuple(int(v) for v in np.mean([c[1] for c in crs],axis=0))
canvas=Image.new('RGB',(W,H),bg)
if len(crs)==1 and '--plano' not in sys.argv:
    im0=Image.open(fotos[0]).convert('RGB'); a0=np.asarray(im0).copy(); bg0=np.median(np.concatenate([a0[:20].reshape(-1,3),a0[-20:].reshape(-1,3)]),axis=0); mk0=Image.fromarray(((np.abs(a0.astype(int)-bg0).sum(2)>25)*255).astype(np.uint8)).filter(ImageFilter.MaxFilter(41)); a0[np.asarray(mk0)>0]=bg0.astype(np.uint8); im0=Image.fromarray(a0).filter(ImageFilter.GaussianBlur(40)); sc=max(W/im0.width,H/im0.height); cv=im0.resize((int(im0.width*sc)+1,int(im0.height*sc)+1)); cv=cv.crop(((cv.width-W)//2,(cv.height-H)//2,(cv.width-W)//2+W,(cv.height-H)//2+H)).filter(ImageFilter.GaussianBlur(90)); canvas=cv
gap=40; maxw=(W*0.9-gap*(len(crs)-1))/len(crs); maxh=H*alt
ims=[]
for im,_ in crs:
    s=min(maxw/im.width,maxh/im.height); ims.append(im.resize((int(im.width*s),int(im.height*s)),Image.LANCZOS))
tot=sum(i.width for i in ims)+gap*(len(ims)-1); x=(W-tot)//2
for im in ims:
    # borda LEVE: so um degrade fino no fundo do recorte; o produto em si nunca e esfumacado
    from PIL import ImageDraw, ImageChops
    r=max(3,min(im.size)//60)
    mk=Image.new('L',im.size,0); ImageDraw.Draw(mk).rectangle([r,r,im.width-r,im.height-r],fill=255); mk=mk.filter(ImageFilter.GaussianBlur(r/2))
    a=np.asarray(im).astype(int); pm=Image.fromarray(((np.abs(a-np.array(bg)).sum(2)>40)*255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(1))
    mk=ImageChops.lighter(mk,pm)
    canvas.paste(im,(x,int(H*0.52-im.height/2)),mk); x+=im.width+gap
canvas.save(out,quality=95); print(out,[i.size for i in ims])
