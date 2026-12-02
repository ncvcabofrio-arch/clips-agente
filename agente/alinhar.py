"""Recoloca o produto ORIGINAL (foto oficial recortada) por cima da cena gerada pela IA de imagem,
alinhado por homografia (SIFT). Fica a luz/sombra/cenario da IA e os pixels reais do produto.
    python3 alinhar.py <cena_ia.png> <produto_recortado.png> <saida.jpg>"""
import sys, cv2, numpy as np
cena = cv2.imread(sys.argv[1]); prod = cv2.imread(sys.argv[2], cv2.IMREAD_UNCHANGED)
alpha = prod[:, :, 3]; rgb = prod[:, :, :3]
g1 = cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY); g2 = cv2.cvtColor(cena, cv2.COLOR_BGR2GRAY)
sift = cv2.SIFT_create(8000)
k1, d1 = sift.detectAndCompute(g1, (alpha > 128).astype(np.uint8))
k2, d2 = sift.detectAndCompute(g2, None)
m = cv2.BFMatcher().knnMatch(d1, d2, k=2)
bons = [a for a, b in m if a.distance < 0.75 * b.distance]
src = np.float32([k1[a.queryIdx].pt for a in bons]); dst = np.float32([k2[a.trainIdx].pt for a in bons])
H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
inl = int(mask.sum()); print(f"pontos: {len(bons)} bons, {inl} inliers")
h, w = cena.shape[:2]
wp = cv2.warpPerspective(rgb, H, (w, h), flags=cv2.INTER_LANCZOS4)
wa = cv2.warpPerspective(alpha, H, (w, h), flags=cv2.INTER_LINEAR).astype(np.float32) / 255.0
wa = cv2.erode(wa, np.ones((3, 3), np.uint8))  # borda limpa, evita halo
a3 = cv2.merge([wa, wa, wa])
out = (wp * a3 + cena * (1 - a3)).astype(np.uint8)
# erro de alinhamento: diferenca media dentro do produto
dif = np.abs(cv2.GaussianBlur(wp, (5, 5), 0).astype(int) - cv2.GaussianBlur(cena, (5, 5), 0).astype(int)).mean(axis=2)
print("diferenca media no produto:", round(float(dif[wa > 0.9].mean()), 1))
cv2.imwrite(sys.argv[3], out, [cv2.IMWRITE_JPEG_QUALITY, 95])
