"""Recorta o produto de uma foto de fundo branco -> PNG com transparencia.
    python3 recorte.py entrada.jpg saida.png"""
import sys, numpy as np, cv2
im=cv2.imread(sys.argv[1]); h,w=im.shape[:2]
bg=np.median(np.concatenate([im[:8].reshape(-1,3),im[-8:].reshape(-1,3),im[:,:8].reshape(-1,3),im[:,-8:].reshape(-1,3)]),axis=0)
d=np.abs(im.astype(int)-bg).sum(2)
m=(d>30).astype(np.uint8)*255
m=cv2.morphologyEx(m,cv2.MORPH_CLOSE,np.ones((9,9),np.uint8))
ff=m.copy(); mask=np.zeros((h+2,w+2),np.uint8); cv2.floodFill(ff,mask,(0,0),255); m=m|cv2.bitwise_not(ff)
n,lab,st,_=cv2.connectedComponentsWithStats(m)
keep=np.zeros_like(m)
for i in range(1,n):
    if st[i,cv2.CC_STAT_AREA]>0.002*h*w: keep[lab==i]=255
a=cv2.GaussianBlur(keep,(3,3),0)
ys,xs=np.where(keep>0); y0,y1,x0,x1=ys.min(),ys.max(),xs.min(),xs.max()
out=np.dstack([im,a])[max(0,y0-4):y1+5,max(0,x0-4):x1+5]
cv2.imwrite(sys.argv[2],out); print(sys.argv[2],out.shape)
