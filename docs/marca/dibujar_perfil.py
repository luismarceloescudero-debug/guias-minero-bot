"""Avatar del bot y foto del grupo (PNG 1024x1024), colores del flyer.

El texto de abajo es TEXTO; el código no nombra clientes."""
import sys
from PIL import Image, ImageDraw, ImageFont

CIRUELA, AMARILLO, CIELO, VERDE = (68, 38, 77), (238, 213, 0), (223, 241, 251), (47, 158, 91)
PIEDRAS = [(154, 138, 123), (179, 163, 147), (141, 125, 110), (168, 151, 134)]
SS = 2                      # se dibuja al doble y se reduce (bordes suaves)
L = 1024 * SS
FUENTE = "C:/Windows/Fonts/seguibl.ttf"
TEXTO = "MINERAS"


def camion(d, ox, oy, esc, cuerpo, tinta, vidrio, rueda, llanta):
    """El camión del flyer (tractor + batea con piedras). Diseño en unidades de 310x136."""
    P = lambda x, y: (ox + x * esc, oy + y * esc)
    def circ(cx, cy, r, color):
        x, y = P(cx, cy); d.ellipse([x - r * esc, y - r * esc, x + r * esc, y + r * esc], fill=color)
    for (cx, cy, r), c in zip([(60, 40, 16), (92, 34, 20), (128, 38, 17), (160, 40, 15), (110, 22, 12)],
                              PIEDRAS + PIEDRAS[:1]):
        circ(cx, cy, r, c)
    d.polygon([P(24, 44), P(206, 44), P(194, 100), P(36, 100)], fill=cuerpo, outline=tinta, width=int(5 * esc))
    d.rectangle([P(20, 100), P(300, 110)], fill=tinta)
    d.rectangle([P(228, 14), P(235, 40)], fill=tinta)
    d.polygon([P(220, 40), P(270, 40), P(285, 44), P(296, 60), P(302, 100), P(220, 100)], fill=tinta)
    d.rounded_rectangle([P(252, 48), P(286, 76)], radius=int(6 * esc), fill=vidrio)
    circ(298, 94, 5, cuerpo)
    for x in (62, 100, 170, 238, 280):
        circ(x, 118, 15, rueda)
        circ(x, 118, 6, llanta)


def texto_centrado(d, y, txt, tam, color):
    f = ImageFont.truetype(FUENTE, tam)
    w = d.textbbox((0, 0), txt, font=f)[2]
    d.text(((L - w) / 2, y), txt, font=f, fill=color)


def avatar(ruta):
    im = Image.new("RGB", (L, L), CIRUELA)
    d = ImageDraw.Draw(im)
    esc = L * 0.62 / 310
    # sobre fondo ciruela, cabina y chasis en crema para que se vean
    camion(d, (L - 310 * esc) / 2, L * 0.22, esc, AMARILLO, (255, 253, 242), (110, 74, 120), (25, 12, 30), AMARILLO)
    texto_centrado(d, L * 0.585, "GUÍAS", int(L * 0.15), AMARILLO)
    texto_centrado(d, L * 0.755, TEXTO, int(L * 0.055), CIELO)
    im.resize((1024, 1024), Image.LANCZOS).save(ruta)


def grupo(ruta):
    im = Image.new("RGB", (L, L), AMARILLO)
    d = ImageDraw.Draw(im)
    # guía (hoja) con tilde, detrás y a la derecha del camión
    hx, hy, hw, hh = L * 0.50, L * 0.14, L * 0.30, L * 0.38
    d.polygon([(hx, hy), (hx + hw * 0.72, hy), (hx + hw, hy + hw * 0.28), (hx + hw, hy + hh), (hx, hy + hh)],
              fill=(255, 253, 242), outline=CIRUELA, width=int(L * 0.012))
    for i, ancho in enumerate((0.7, 0.55, 0.62)):
        y = hy + hh * (0.38 + i * 0.14)
        d.rounded_rectangle([hx + hw * 0.15, y, hx + hw * (0.15 + ancho * 0.75), y + L * 0.018],
                            radius=int(L * 0.009), fill=CIRUELA)
    cx, cy, r = hx + hw * 0.92, hy + hh * 0.92, L * 0.085
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=VERDE, outline=(255, 253, 242), width=int(L * 0.01))
    d.line([(cx - r * 0.45, cy + r * 0.02), (cx - r * 0.1, cy + r * 0.38), (cx + r * 0.5, cy - r * 0.35)],
           fill="white", width=int(L * 0.022), joint="curve")
    esc = L * 0.60 / 310
    camion(d, L * 0.12, L * 0.33, esc, (255, 253, 242), CIRUELA, CIELO, (43, 24, 48), AMARILLO)
    texto_centrado(d, L * 0.64, "GUÍAS", int(L * 0.13), CIRUELA)
    texto_centrado(d, L * 0.785, TEXTO, int(L * 0.06), CIRUELA)
    im.resize((1024, 1024), Image.LANCZOS).save(ruta)


if __name__ == "__main__":
    avatar(sys.argv[1])
    grupo(sys.argv[2])
