"""Arma el video tutorial del bot (vertical 1080x1920, para mandar por Telegram o WhatsApp).

Dibuja cada escena como un chat de Telegram con Pillow, narra con la voz argentina es-AR-TomasNeural
(edge-tts, gratis, necesita internet) y lo une con ffmpeg. Los datos del chofer son inventados.

Uso:  python docs/tutorial/hacer_video.py <salida.mp4>
Requiere: pip install pillow edge-tts  ·  ffmpeg en el PATH
"""
import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

AQUI = Path(__file__).resolve().parent
AVATAR = AQUI.parent / "marca" / "avatar-bot.png"
FUENTES = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
VOZ = "es-AR-TomasNeural"
W, H = 1080, 1920
BANDA = 330            # alto del cartel de arriba (título del paso)
CAB = 130              # cabecera de Telegram
PIE = 130              # barra de escribir
AZUL, AMARILLO = (36, 84, 148), (255, 204, 0)


def fuente(nombre, tam):
    return ImageFont.truetype(str(FUENTES / nombre), tam)


F_TXT, F_NEG, F_CHICO = fuente("segoeui.ttf", 44), fuente("segoeuib.ttf", 44), fuente("segoeui.ttf", 30)
F_TIT, F_SUB = fuente("segoeuib.ttf", 66), fuente("segoeui.ttf", 42)
F_EMO = {t: fuente("seguiemj.ttf", t) for t in (30, 40, 42, 44, 66, 90)}


def es_emoji(c):
    o = ord(c)
    return o >= 0x1F000 or 0x2600 <= o <= 0x27BF or o in (0x2194, 0x23F8)


def trozos(texto, f):
    """Parte el texto en tramos de letra común y de emoji (cada uno con su fuente)."""
    out = []
    for c in texto.replace("\ufe0f", ""):
        ff = F_EMO[f.size] if es_emoji(c) else f
        if out and out[-1][1] is ff:
            out[-1][0] += c
        else:
            out.append([c, ff])
    return out


def ancho(texto, f):
    return sum(ff.getlength(t) for t, ff in trozos(texto, f))


def escribir(d, xy, texto, f, color):
    x, y = xy
    for t, ff in trozos(texto, f):
        emo = ff in F_EMO.values()
        d.text((x, y + (int(f.size * 0.18) if emo else 0)), t, font=ff, fill=color, embedded_color=emo)
        x += ff.getlength(t)


def cortar(texto, f, maximo):
    lineas = []
    for parrafo in texto.split("\n"):
        actual = ""
        for palabra in parrafo.split(" "):
            prueba = (actual + " " + palabra).strip()
            if ancho(prueba, f) <= maximo or not actual:
                actual = prueba
            else:
                lineas.append(actual)
                actual = palabra
        lineas.append(actual)
    return lineas


# ---------- piezas del chat ----------
# Cada mensaje: {"de": "yo"|"bot", "texto": str, "botones": [[str]], "pdf": nombre, "marcar": texto de botón}

def alto_msg(m):
    if m.get("pdf"):
        return 150
    lin = cortar(m["texto"], F_TXT, 760)
    h = 36 + len(lin) * 60 + 26
    return h + sum(80 for _ in m.get("botones", []))


def dibujar_msg(d, y, m):
    yo = m["de"] == "yo"
    if m.get("pdf"):
        bw, bh = 640, 150
        x = W - 40 - bw if yo else 40
        d.rounded_rectangle((x, y, x + bw, y + bh), 28, fill=(255, 255, 255))
        d.ellipse((x + 24, y + 30, x + 114, y + 120), fill=(64, 155, 230))
        escribir(d, (x + 45, y + 42), "📄", F_EMO[40], (255, 255, 255))
        escribir(d, (x + 136, y + 34), m["pdf"], F_NEG, (30, 30, 30))
        escribir(d, (x + 136, y + 88), "112 KB · PDF", F_CHICO, (120, 130, 140))
        return bh
    lin = cortar(m["texto"], F_TXT, 760)
    bw = max(ancho(l, F_TXT) for l in lin) + 56
    bh = 36 + len(lin) * 60 + 26 - 20
    x = W - 40 - bw if yo else 40
    d.rounded_rectangle((x, y, x + bw, y + bh), 28, fill=(225, 250, 200) if yo else (255, 255, 255))
    for i, l in enumerate(lin):
        escribir(d, (x + 28, y + 22 + i * 60), l, F_TXT, (25, 25, 25))
    yb = y + bh + 8
    for fila in m.get("botones", []):
        n = len(fila)
        bwid = (max(bw, 760) - (n - 1) * 8) / n
        for j, b in enumerate(fila):
            bx = x + j * (bwid + 8)
            marcado = m.get("marcar") == b
            d.rounded_rectangle((bx, yb, bx + bwid, yb + 68), 20,
                                fill=(255, 214, 10) if marcado else (110, 140, 165))
            tw = ancho(b, F_TXT)
            escribir(d, (bx + (bwid - tw) / 2, yb + 8), b, F_TXT, (20, 20, 20) if marcado else (255, 255, 255))
        yb += 80
    return yb - y - 8 + 20 * 0


def lienzo(titulo, sub, mensajes, menu=False):
    im = Image.new("RGB", (W, H), (205, 222, 236))
    d = ImageDraw.Draw(im)
    # cartel de arriba
    d.rectangle((0, 0, W, BANDA), fill=AZUL)
    y = 52
    for l in cortar(titulo, F_TIT, W - 100):
        escribir(d, ((W - ancho(l, F_TIT)) / 2, y), l, F_TIT, AMARILLO)
        y += 84
    for l in cortar(sub, F_SUB, W - 100):
        escribir(d, ((W - ancho(l, F_SUB)) / 2, y + 6), l, F_SUB, (255, 255, 255))
        y += 56
    # cabecera de Telegram
    d.rectangle((0, BANDA, W, BANDA + CAB), fill=(82, 136, 193))
    av = Image.open(AVATAR).convert("RGBA").resize((92, 92))
    mask = Image.new("L", (92, 92), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 92, 92), fill=255)
    im.paste(av, (40, BANDA + 19), mask)
    escribir(d, (156, BANDA + 18), "Guías Hormiserv", F_NEG, (255, 255, 255))
    escribir(d, (156, BANDA + 70), "bot", F_CHICO, (220, 232, 245))
    # mensajes, pegados abajo como en Telegram
    tope, piso = BANDA + CAB + 24, H - PIE - 24
    alturas = [alto_msg(m) for m in mensajes]
    y = piso - sum(alturas) - 22 * (len(alturas) - 1)
    for m, h in zip(mensajes, alturas):
        if y + h > tope:
            dibujar_msg(d, y, m)
        y += h + 22
    d.rectangle((0, BANDA, W, BANDA + CAB), fill=(82, 136, 193))  # tapa lo que sube de más
    im.paste(av, (40, BANDA + 19), mask)
    escribir(d, (156, BANDA + 18), "Guías Hormiserv", F_NEG, (255, 255, 255))
    escribir(d, (156, BANDA + 70), "bot", F_CHICO, (220, 232, 245))
    # barra de escribir con el botón Menú
    d.rectangle((0, H - PIE, W, H), fill=(255, 255, 255))
    d.rounded_rectangle((28, H - PIE + 28, 228, H - 28), 37,
                        fill=(255, 214, 10) if menu else (82, 136, 193))
    escribir(d, (56, H - PIE + 34), "≡ Menú", F_NEG, (20, 20, 20) if menu else (255, 255, 255))
    escribir(d, (262, H - PIE + 40), "Mensaje", F_TXT, (160, 165, 170))
    if menu:
        items = [("/start", "Cómo usar el bot"), ("/alta", "Darte de alta: tu DNI"),
                 ("/id", "Ver tu ID de Telegram"), ("/mejora", "Pedir un cambio en el bot")]
        top = H - PIE - 20 - len(items) * 110
        d.rounded_rectangle((28, top, W - 28, H - PIE - 14), 28, fill=(255, 255, 255), outline=(180, 190, 200), width=3)
        for i, (c, t) in enumerate(items):
            yy = top + 20 + i * 110
            escribir(d, (64, yy + 10), c, F_NEG, (40, 110, 190))
            escribir(d, (300, yy + 12), t, F_TXT, (60, 60, 60))
    return im


def tarjeta(grande, chico, emoji):
    im = Image.new("RGB", (W, H), AZUL)
    d = ImageDraw.Draw(im)
    av = Image.open(AVATAR).convert("RGBA").resize((380, 380))
    mask = Image.new("L", (380, 380), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 380, 380), fill=255)
    im.paste(av, ((W - 380) // 2, 330), mask)
    y = 800
    for l in cortar(grande, F_TIT, W - 120):
        escribir(d, ((W - ancho(l, F_TIT)) / 2, y), l, F_TIT, AMARILLO)
        y += 88
    y += 30
    for l in cortar(chico, F_SUB, W - 140):
        escribir(d, ((W - ancho(l, F_SUB)) / 2, y), l, F_SUB, (255, 255, 255))
        y += 60
    escribir(d, ((W - ancho(emoji, F_EMO[90])) / 2, y + 60), emoji, F_EMO[90], (255, 255, 255))
    return im


# ---------- guion ----------
# Cada escena: narración y pasos (fracción del audio en que aparece, imagen).

ALTA = {"de": "yo", "texto": "/alta 12345678"}
ALTA_R1 = {"de": "bot", "texto": "Listo, Marcelo tiene que aprobar tu alta. Te aviso."}
ALTA_R2 = {"de": "bot", "texto": "✅ Listo Juan Pérez, ya podés pedir guías. Ej: guía a San Martín TR21 BA15"}
PEDIDO = {"de": "yo", "texto": "guía a San Martín TR21 BA15"}
CONFIRMA = {"de": "bot", "texto": "Hola Juan! Antes de emitir la guía, confirmá:\n👤 Chofer: JUAN PÉREZ (DNI 12345678)\n"
            "🚛 TR21 (AB123CD) con BA15 (AC456EF), 6 ejes\n📍 Cantera Hormiserv → San Martín",
            "botones": [["✅ Sí, es así"], ["👤 Otro chofer", "🚛 Otro conjunto"]]}
EMITIDA = {"de": "bot", "texto": "✅ Guía emitida\nChofer: JUAN PÉREZ\nConjunto: TR21 – BA15 · propio\n"
           "Cantera Hormiserv → San Martín\nFecha: hoy 08:30\ntransporteminero.mendoza.gov.ar/…"}
PDF = {"de": "bot", "pdf": "guia-6aec62107f.pdf"}
MEJORA = {"de": "yo", "texto": "/mejora que me avise cuando sale la guía"}
MEJORA_R = {"de": "bot", "texto": "Recibido, se lo pasé a Marcelo."}


def escenas():
    t1 = ("1. Darte de alta", "Una sola vez, con tu DNI")
    t2 = ("2. Pedir la guía", "Destino, tractor y batea")
    t3 = ("3. Te llega la guía", "Con el link y el PDF")
    return [
        ("Hola. Este es el bot de guías de Hormiserv en Telegram. "
         "En un minuto te muestro cómo se usa, con las novedades de esta semana.",
         [(0, tarjeta("Guías Hormiserv por Telegram", "Cómo pedir tu guía, en un minuto", "🚛"))]),
        ("Novedad: abajo, al lado de donde escribís, ahora está el botón Menú. "
         "Ahí tenés los comandos, para no tener que acordártelos.",
         [(0, lienzo("Nuevo: botón Menú", "Todos los comandos a mano", [])),
          (0.45, lienzo("Nuevo: botón Menú", "Todos los comandos a mano", [], menu=True))]),
        ("Lo primero, una sola vez: mandá barra alta y tu DNI. "
         "Marcelo te aprueba, y el bot te avisa que ya podés pedir guías.",
         [(0, lienzo(*t1, [])), (0.12, lienzo(*t1, [ALTA])), (0.4, lienzo(*t1, [ALTA, ALTA_R1])),
          (0.7, lienzo(*t1, [ALTA, ALTA_R1, ALTA_R2]))]),
        ("Para pedir una guía, escribí: guía a, el destino, el tractor y la batea. "
         "El bot te muestra el chofer, el camión y el viaje. Si está todo bien, tocá: Sí, es así.",
         [(0, lienzo(*t2, [])), (0.08, lienzo(*t2, [PEDIDO])), (0.4, lienzo(*t2, [PEDIDO, CONFIRMA])),
          (0.85, lienzo(*t2, [PEDIDO, dict(CONFIRMA, marcar="✅ Sí, es así")]))]),
        ("En uno o dos minutos te llega la guía, con el link. "
         "Y ahora también el PDF, listo para mostrar en el control.",
         [(0, lienzo(*t3, [PEDIDO, dict(CONFIRMA, marcar="✅ Sí, es así")])),
          (0.1, lienzo(*t3, [PEDIDO, dict(CONFIRMA, marcar="✅ Sí, es así"), EMITIDA])),
          (0.55, lienzo("Nuevo: llega el PDF", "Listo para mostrar en el control", [EMITIDA, PDF]))]),
        ("Otra novedad: si querés que el bot haga algo distinto, mandá barra mejora y contalo. "
         "Le llega directo a Marcelo.",
         [(0, lienzo("Nuevo: /mejora", "Pedí cambios en el bot", [])),
          (0.3, lienzo("Nuevo: /mejora", "Pedí cambios en el bot", [MEJORA])),
          (0.6, lienzo("Nuevo: /mejora", "Pedí cambios en el bot", [MEJORA, MEJORA_R]))]),
        ("Y si te olvidás de algo, mandá barra start y el bot te explica todo. ¡Buen viaje!",
         [(0, tarjeta("¿Dudas? Mandá /start", "El bot te explica todo. ¡Buen viaje!", "👍"))]),
    ]


async def narrar(texto, destino):
    import edge_tts
    await edge_tts.Communicate(texto, VOZ, rate="-5%").save(str(destino))


def duracion(archivo):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(archivo)], capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def main(salida):
    salida = Path(salida).resolve()
    salida.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        lista, audios, inicio, n = [], [], 0.0, 0
        for i, (texto, pasos) in enumerate(escenas()):
            mp3 = tmp / f"voz{i}.mp3"
            asyncio.run(narrar(texto, mp3))
            dur_voz = duracion(mp3)
            total = dur_voz + 0.9
            audios.append((mp3, inicio + 0.3))
            for j, (frac, img) in enumerate(pasos):
                fin = pasos[j + 1][0] * dur_voz if j + 1 < len(pasos) else total
                png = tmp / f"f{n:03d}.png"
                img.save(png)
                lista.append((png, fin - frac * dur_voz))
                n += 1
            inicio += total
        concat = tmp / "lista.txt"
        concat.write_text("".join(f"file '{p.as_posix()}'\nduration {d:.3f}\n" for p, d in lista)
                          + f"file '{lista[-1][0].as_posix()}'\n", encoding="utf-8")
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat)]
        for mp3, _ in audios:
            cmd += ["-i", str(mp3)]
        filtros = "".join(f"[{k + 1}:a]adelay={int(t * 1000)}:all=1[a{k}];" for k, (_, t) in enumerate(audios))
        filtros += "".join(f"[a{k}]" for k in range(len(audios))) + f"amix=inputs={len(audios)}:normalize=0[a]"
        cmd += ["-filter_complex", filtros, "-map", "0:v", "-map", "[a]", "-r", "30", "-c:v", "libx264",
                "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-b:a", "128k",
                "-t", f"{inicio:.2f}", "-movflags", "+faststart", str(salida)]
        subprocess.run(cmd, check=True)
    print(f"Listo: {salida} ({inicio:.1f} s)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "tutorial-guias-hormiserv.mp4")
