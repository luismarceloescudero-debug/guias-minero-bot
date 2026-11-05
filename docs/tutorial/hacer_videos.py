"""Arma los dos videos tutoriales del bot, con el mismo dibujo que el flyer "Guía Fácil Hormiserv".

- choferes: cómo pedir la guía en 5 pasos (más /mejora). Sin comandos de admin.
- marcelo: el panel de Marcelo (menú, choferes, tractores, bateas, flota, mejoras, PDF, estado, prueba).

Cada escena se dibuja en escenario.html (Chromium con Playwright, 540x960 a escala 2 = 1080x1920),
con voz en off argentina (edge-tts, es-AR-TomasNeural) y se une con ffmpeg. Datos de ejemplo inventados.

Uso:  python docs/tutorial/hacer_videos.py <carpeta de salida> [choferes|marcelo]
Requiere: pip install playwright edge-tts  ·  python -m playwright install chromium  ·  ffmpeg en el PATH
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
VOZ, FPS = "es-AR-TomasNeural", 24
PRE = 0.4    # silencio antes de cada narración
POS = 1.1    # pausa al final de cada escena

# ---------- guiones ----------
# En "charla", f = momento (fracción de la narración) en que aparece el mensaje.
# Lo que dice la voz va escrito como se pronuncia ("barra alta", "te erre veintiuno").

CHOFERES = [
    {"tipo": "portada", "fondo": "amarillo", "chip": "Hormiserv · para choferes",
     "titulo": "¡Pedí tu guía en 5 pasos!",
     "texto": "Con el celular, por Telegram. El bot hace la guía y te manda el link y el PDF. Así de fácil.",
     "chip2": "Bot: @mescudero_bot",
     "voz": "¡Hola! Te muestro cómo pedir tu guía de Hormiserv por Telegram. Son cinco pasos, y es muy fácil."},
    {"tipo": "paso", "numero": 1, "icono": "celu", "etiqueta": "Paso 1 de 5", "titulo": "Abrí el bot",
     "texto": "En Telegram buscá @mescudero_bot y tocá INICIAR.",
     "charla": [{"de": "yo", "txt": "/start", "f": 0.45},
                {"de": "bot", "txt": "¡Hola! Soy el bot de guías de Hormiserv. Para empezar mandá /alta y tu DNI.", "f": 0.75}],
     "voz": "Paso uno. En Telegram, buscá arroba mescudero bot, y tocá Iniciar. El bot te saluda."},
    {"tipo": "paso", "numero": 2, "icono": "carnet", "etiqueta": "Paso 2 de 5", "titulo": "Decí quién sos",
     "texto": "Escribí /alta y tu DNI (o tu CUIL). Se hace una sola vez. Esperá el OK de Marcelo.",
     "charla": [{"de": "yo", "txt": "/alta 12345678", "f": 0.3},
                {"de": "bot", "txt": "Listo, Marcelo tiene que aprobar tu alta. Te aviso.", "f": 0.55},
                {"de": "bot", "txt": "✅ Listo, ya podés pedir guías.", "f": 0.85}],
     "voz": "Paso dos, una sola vez. Escribí barra alta, y tu DNI. Cuando Marcelo te aprueba, el bot te avisa."},
    {"tipo": "formula", "fondo": "papel", "etiqueta": "La fórmula mágica", "titulo": "Escribí siempre estas 4 piezas",
     "bloques": [["guía a", "la palabra", 0.2], ["San Martín", "adónde vas", 0.35],
                 ["TR21", "tu tractor", 0.5], ["BA15", "tu batea", 0.62]],
     "ejemplo": "guía a San Martín TR21 BA15", "ejemplo_f": 0.78,
     "voz": "Para pedir la guía, usá la fórmula mágica: guía a, adónde vas, tu tractor, y tu batea. "
            "Queda así: guía a San Martín, te erre veintiuno, be a quince."},
    {"tipo": "paso", "numero": 3, "icono": "globo", "etiqueta": "Paso 3 de 5", "titulo": "Pedí la guía",
     "texto": "Usá la fórmula. Si está todo, la guía sale directo. Podés pedirla en el chat del bot o en el grupo.",
     "charla": [{"de": "yo", "txt": "guía a San Martín TR21 BA15", "f": 0.25},
                {"de": "bot", "guia": True, "f": 0.7}],
     "voz": "Paso tres. Mandá el pedido con la fórmula, en el chat del bot o en el grupo. Si está todo, la guía sale directo."},
    {"tipo": "paso", "numero": 4, "icono": "ok", "etiqueta": "Paso 4 de 5", "titulo": "Si falta algo, confirmá",
     "texto": "El bot te muestra quién maneja, el camión y el viaje. Si está bien, tocá Sí. Si no, Otro chofer u Otro conjunto.",
     "charla": [{"de": "yo", "txt": "guía a San Martín", "f": 0.12},
                {"de": "bot", "txt": "Antes de emitir la guía, confirmá:\n👤 Chofer: JUAN PÉREZ\n🚛 TR21 con BA15, 6 ejes\n📍 La ripiera (Luján) → San Martín",
                 "botones": ["✅ Sí", "👤 Otro chofer", "🚛 Otro conjunto"], "f": 0.35},
                {"de": "yo", "txt": "✅ Sí, es así", "f": 0.8}],
     "voz": "Paso cuatro. Si falta algo, o el camión es de otro chofer, el bot te muestra quién maneja, el camión y el viaje. "
            "Si está bien, tocá Sí. Si no, tocá Otro chofer, u Otro conjunto."},
    {"tipo": "paso", "numero": 5, "icono": "guia", "etiqueta": "Paso 5 de 5", "titulo": "¡Llegó tu guía!",
     "texto": "Te llega el link y el PDF de la guía. Guardalo y mostralo en el control cuando te lo pidan.",
     "charla": [{"de": "bot", "guia": True, "f": 0.25}],
     "voz": "Paso cinco. ¡Llegó tu guía! Te llega el link y el PDF. Guardalo, y mostralo en el control cuando te lo pidan."},
    {"tipo": "paso", "icono": "idea", "etiqueta": "Nuevo", "titulo": "¿Querés que el bot cambie algo?",
     "texto": "Escribí /mejora y contá qué querés. Le llega directo a Marcelo.",
     "charla": [{"de": "yo", "txt": "/mejora que me avise cuando sale la guía", "f": 0.45},
                {"de": "bot", "txt": "Recibido, se lo pasé a Marcelo.", "f": 0.8}],
     "voz": "Y algo nuevo: si querés que el bot haga algo distinto, escribí barra mejora, y contalo. Le llega directo a Marcelo."},
    {"tipo": "cierre", "fondo": "ciruela", "titulo": "¡Buen viaje!",
     "texto": "Si el bot tarda, esperá 1 o 2 minutos y no lo mandes de nuevo.",
     "voz": "Si el bot tarda, esperá uno o dos minutos, y no lo mandes de nuevo. ¡Buen viaje!"},
]

MENU_ADMIN = [("/estado", "Cómo está el bot hoy"), ("/flota", "Ver la flota"), ("/chofer", "Agregar chofer"),
              ("/tractor", "Agregar tractor"), ("/batea", "Agregar batea"), ("/conjunto", "Cambiar conjunto"),
              ("/baja", "Dar de baja una batea"), ("/pausa /seguir", "Frenar o seguir"),
              ("/prueba", "Probar (guía real)"), ("/pdf", "Reenviar un PDF")]

MARCELO = [
    {"tipo": "portada", "fondo": "amarillo", "chip": "Hormiserv · para Marcelo", "titulo": "Tu panel de control",
     "texto": "La flota y el bot se manejan escribiéndole al bot, por privado.", "chip2": "Solo vos ves estos comandos",
     "voz": "Marcelo, este video es para vos: cómo manejar la flota y el bot desde Telegram, escribiéndole por privado."},
    {"tipo": "paso", "icono": "menu", "etiqueta": "Nuevo · el menú", "titulo": "Tocá Menú",
     "texto": "Los choferes ven 4 comandos. Vos ves todos los tuyos, con un ejemplo de cada uno.",
     "charla": [], "menu": {"f": 0.35, "items": MENU_ADMIN},
     "voz": "Abajo, al lado de donde escribís, está el botón Menú. Los choferes ven cuatro comandos. Vos ves todos los tuyos."},
    {"tipo": "paso", "numero": 1, "icono": "persona", "etiqueta": "Choferes", "titulo": "Sumar un chofer",
     "texto": "/chofer, el DNI y el nombre. Después el chofer manda /alta y vos tocás Aprobar.",
     "charla": [{"de": "yo", "txt": "/chofer 12345678 JUAN PEREZ", "f": 0.15},
                {"de": "bot", "txt": "✅ Chofer agregado: JUAN PEREZ (DNI 12345678). Ya puede darse de alta con /alta 12345678", "f": 0.35},
                {"de": "bot", "txt": "Alta pedida: JUAN PEREZ (DNI 12345678). ¿La apruebo?",
                 "botones": ["✅ Aprobar", "❌ Rechazar"], "f": 0.75}],
     "voz": "Para sumar un chofer: barra chofer, el DNI, y el nombre. Después él manda su alta, "
            "y a vos te llega el aviso: tocás Aprobar, y listo."},
    {"tipo": "paso", "numero": 2, "icono": "camion", "etiqueta": "Camiones", "titulo": "Tractor nuevo, todo junto",
     "texto": "/tractor, número, patente y ejes. Si querés, en el mismo mensaje: la batea y el chofer.",
     "charla": [{"de": "yo", "txt": "/tractor TR40 AB123CD 6 BA23 Perez", "f": 0.2},
                {"de": "bot", "txt": "✅ Tractor agregado: TR40 (AB123CD) + BA23 (AC456EF) · 6 ejes · Juan Perez\n"
                                     "Para que salga como propio, cargalo también en Mis Camiones del sistema.", "f": 0.6}],
     "voz": "Para un tractor nuevo: barra tractor, el número, la patente y los ejes. Y en el mismo mensaje, si querés, "
            "la batea y el chofer. El bot te contesta en una línea lo que quedó."},
    {"tipo": "paso", "numero": 3, "icono": "lista", "etiqueta": "Camiones", "titulo": "Bateas y conjuntos",
     "texto": "/batea carga una batea nueva. /conjunto cambia quién va con quién. /baja saca una batea vendida.",
     "charla": [{"de": "yo", "txt": "/batea BA23 AC456EF", "f": 0.1},
                {"de": "bot", "txt": "✅ Batea BA23 (AC456EF) cargada.", "f": 0.22},
                {"de": "yo", "txt": "/conjunto TR18 BA14 Perez", "f": 0.42},
                {"de": "bot", "txt": "✅ Conjunto: TR18 (AA111AA) + BA14 (AB222BB) · 6 ejes · Juan Perez", "f": 0.55},
                {"de": "yo", "txt": "/baja BA09", "f": 0.75},
                {"de": "bot", "txt": "✅ Batea BA09 dada de baja (y sacada de su conjunto).", "f": 0.87}],
     "voz": "Barra batea carga una batea nueva. Barra conjunto cambia qué tractor va con qué batea, y con qué chofer. "
            "Y barra baja saca una batea vendida."},
    {"tipo": "paso", "numero": 4, "icono": "lista", "etiqueta": "Camiones", "titulo": "Ver toda la flota",
     "texto": "/flota te muestra cada tractor con su batea, sus ejes y su chofer.",
     "charla": [{"de": "yo", "txt": "/flota", "f": 0.25},
                {"de": "bot", "txt": "• TR18 (AA111AA) + BA14 (AB222BB) · 6 ejes · Juan Perez\n"
                                     "• TR21 (AB123CD) + BA15 (AC456EF) · 6 ejes · Pedro Gómez\n"
                                     "• TR40 (AB123CD) + BA23 (AC456EF) · 6 ejes · Juan Perez\n"
                                     "• VL11 (AD333DD) + sin batea · 3 ejes · Luis Díaz", "f": 0.5}],
     "voz": "Con barra flota ves todo junto: cada tractor, con su batea, sus ejes y su chofer."},
    {"tipo": "paso", "numero": 5, "icono": "idea", "etiqueta": "Nuevo · mejoras", "titulo": "Te llegan los pedidos",
     "texto": "Cuando alguien manda /mejora, te llega acá y queda anotado en GitHub.",
     "charla": [{"de": "bot", "txt": "💡 Pedido de mejora de JUAN PEREZ:\n«que me avise cuando sale la guía»\nAnotado en GitHub: …/issues/12", "f": 0.35}],
     "voz": "Cuando un chofer o una cantera manda barra mejora, te llega acá, y queda anotado en GitHub para hacerlo después."},
    {"tipo": "paso", "numero": 6, "icono": "guia", "etiqueta": "Nuevo · PDF", "titulo": "El PDF de cualquier guía",
     "texto": "Toda guía llega con su PDF. Si falta uno: /pdf y el link o el número de la guía.",
     "charla": [{"de": "yo", "txt": "/pdf 6aec62107f667a4237089b9f", "f": 0.4},
                {"de": "bot", "pdf": "guia-6aec62107f667a4237089b9f.pdf", "f": 0.7}],
     "voz": "Toda guía llega con su PDF. Si te falta uno, mandá barra pdf, y el link de la guía. Te lo reenvía."},
    {"tipo": "paso", "numero": 7, "icono": "reloj", "etiqueta": "Control", "titulo": "Cómo va el día",
     "texto": "/estado: guías de hoy y pedidos pendientes. /pausa frena la emisión sola; /seguir la vuelve a prender.",
     "charla": [{"de": "yo", "txt": "/estado", "f": 0.15},
                {"de": "bot", "txt": "Modo: EMITE\nEmitidas hoy: 7 de 20\nChoferes dados de alta: 12\nPedidos pendientes: 0", "f": 0.35},
                {"de": "yo", "txt": "/pausa", "f": 0.65},
                {"de": "bot", "txt": "⏸ Emisión automática en pausa: todo pedido te lo consulto.", "f": 0.8}],
     "voz": "Barra estado te dice cuántas guías salieron hoy, y si hay pedidos esperando. "
            "Barra pausa frena la emisión automática: todo te lo consulta a vos. Barra seguir la vuelve a prender."},
    {"tipo": "paso", "numero": 8, "icono": "probeta", "etiqueta": "Cuidado", "titulo": "Probar con una guía real",
     "texto": "/prueba sola revisa el sistema sin crear nada. Con un pedido atrás, emite una guía DE VERDAD.",
     "charla": [{"de": "yo", "txt": "/prueba guía a Tunuyán TR21 Perez", "f": 0.35},
                {"de": "bot", "guia": True, "f": 0.7}],
     "voz": "Barra prueba, sola, revisa el sistema sin crear nada. Pero con un pedido atrás, emite una guía de verdad, "
            "al instante. Usala solo cuando haga falta."},
    {"tipo": "cierre", "fondo": "ciruela", "titulo": "¡Listo, Marcelo!",
     "texto": "¿Te olvidaste de algo? Tocá Menú: ahí está todo.",
     "voz": "Y si te olvidás de algo, tocá Menú: ahí está todo."},
]

VIDEOS = {"choferes": CHOFERES, "marcelo": MARCELO}


def narrar(texto, destino):
    # En un proceso aparte: Playwright ya tiene su propio asyncio corriendo en este.
    subprocess.run([sys.executable, "-m", "edge_tts", "--voice", VOZ, "--rate=-6%", "--text", texto,
                    "--write-media", str(destino)], check=True, capture_output=True)


def duracion(archivo):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(archivo)], capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def hacer(nombre, guion, salida, page):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        escenas, audios, inicio = [], [], 0.0
        for i, e in enumerate(guion):
            mp3 = tmp / f"voz{i}.mp3"
            narrar(e["voz"], mp3)
            voz = duracion(mp3)
            en = lambda f: round(PRE + f * voz, 3)  # noqa: E731 - fracción de la narración a segundos
            e = {k: v for k, v in e.items() if k != "voz"}
            e["dur"] = PRE + voz + POS
            e["charla"] = [dict({k: v for k, v in m.items() if k != "f"}, t=en(m["f"])) for m in e.get("charla", [])]
            if "menu" in e:
                e["menu"] = {"t": en(e["menu"]["f"]), "items": e["menu"]["items"]}
            if "bloques" in e:
                e["bloques"] = [[a, b, en(f)] for a, b, f in e["bloques"]]
                e["ejemplo_t"] = en(e.pop("ejemplo_f"))
            escenas.append(e)
            audios.append((mp3, inicio + PRE))
            inicio += e["dur"]
        total = page.evaluate(f"cargar({json.dumps(escenas, ensure_ascii=False)})")
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-"]
        for mp3, _ in audios:
            cmd += ["-i", str(mp3)]
        filtros = "".join(f"[{k + 1}:a]adelay={int(t * 1000)}:all=1[a{k}];" for k, (_, t) in enumerate(audios))
        filtros += "".join(f"[a{k}]" for k in range(len(audios))) + f"amix=inputs={len(audios)}:normalize=0[a]"
        cmd += ["-filter_complex", filtros, "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-preset", "medium", "-crf", "21", "-c:a", "aac", "-b:a", "128k", "-t", f"{total:.2f}",
                "-movflags", "+faststart", str(salida)]
        ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        cuadros = int(total * FPS)
        for n in range(cuadros):
            page.evaluate(f"pintar({n / FPS})")
            ff.stdin.write(page.screenshot(type="jpeg", quality=92))
            if n % (FPS * 10) == 0:
                print(f"  {nombre}: {n // FPS} s de {total:.0f} s", flush=True)
        ff.stdin.close()
        if ff.wait():
            raise SystemExit("ffmpeg falló")
    print(f"Listo: {salida} ({total:.1f} s)")


def main():
    from playwright.sync_api import sync_playwright
    carpeta = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    carpeta.mkdir(parents=True, exist_ok=True)
    cuales = sys.argv[2:] or list(VIDEOS)
    with sync_playwright() as p:
        nav = p.chromium.launch()
        page = nav.new_page(viewport={"width": 540, "height": 960}, device_scale_factor=2)
        page.goto((AQUI / "escenario.html").as_uri())
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(800)
        for nombre in cuales:
            hacer(nombre, VIDEOS[nombre], carpeta / f"tutorial-{nombre}.mp4", page)
        nav.close()


if __name__ == "__main__":
    main()
