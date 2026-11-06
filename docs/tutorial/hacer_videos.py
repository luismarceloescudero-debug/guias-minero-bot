"""Arma los dos videos tutoriales del bot, con el mismo dibujo que el flyer "Guía Fácil Hormiserv".

- choferes: cómo pedir la guía en 5 pasos (más /mejora). Sin comandos de admin.
- marcelo: el panel de Marcelo (menú, choferes, bateas, tractores, conjuntos, bajas, flota, /pdf, mejoras).

Cada escena se dibuja en escenario.html (el estilo del flyer con un celular igual a Telegram de Android;
Chromium con Playwright, 540x960 a escala 2 = 1080x1920),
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
     "texto": "En Telegram tocá la lupa, escribí Guías Hormiserv, abrilo y tocá INICIAR.",
     "buscar": {"desde": 0.08, "toca": 0.4, "hasta": 0.55, "texto": "Guías Hormiserv"},
     "charla": [{"de": "yo", "txt": "/start", "f": 0.62},
                {"de": "bot", "txt": "¡Hola! Soy el bot de guías de Hormiserv. Para empezar mandá /alta y tu DNI.", "f": 0.82}],
     "voz": "Paso uno. En Telegram, tocá la lupa y escribí: Guías Hormiserv. Tocá el bot, después Iniciar, y el bot te saluda."},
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
                {"de": "bot", "txt": "Antes de emitir la guía, confirmá:\n👤 Chofer: JUAN PÉREZ\n🚛 TR21 con BA15, 6 ejes\n📍 Ripiera Luján → Planta San Martín\nhttps://maps.google.com/?q=RN7+Lateral+Sur+Km+1002",
                 "botones": [["✅ Sí, es así"], ["👤 Otro chofer", "🚛 Otro conjunto"],
                             ["📍 Otro origen", "📍 Otro destino"]], "f": 0.35},
                {"de": "yo", "txt": "✅ Sí, es así", "f": 0.8}],
     "voz": "Paso cuatro. Si falta algo, o el camión es de otro chofer, el bot te muestra quién maneja, el camión y el viaje. "
            "Si está bien, tocá Sí. Si no, tocá Otro chofer, u Otro conjunto."},
    {"tipo": "paso", "numero": 5, "icono": "guia", "etiqueta": "Paso 5 de 5", "titulo": "¡Llegó tu guía!",
     "texto": "Te llega el link y el PDF de la guía. Guardalo y mostralo en el control cuando te lo pidan.",
     "charla": [{"de": "bot", "guia": True, "f": 0.25}],
     "voz": "Paso cinco. ¡Llegó tu guía! Te llega el link y el PDF. Guardalo, y mostralo en el control cuando te lo pidan."},
    {"tipo": "paso", "icono": "lista", "etiqueta": "Nuevo", "titulo": "¿Te cambian el viaje?",
     "texto": "Tocá Otro origen u Otro destino y elegí la dirección de la lista. No hace falta escribirla: "
               "el bot te manda el link al mapa.",
     "charla": [{"de": "bot", "txt": "Antes de emitir la guía, confirmá:\n👤 Chofer: JUAN PÉREZ\n🚛 TR21 con BA15, 6 ejes\n📍 Ripiera Luján → Planta San Martín",
                 "botones": [["✅ Sí, es así"], ["👤 Otro chofer", "🚛 Otro conjunto"],
                             ["📍 Otro origen", "📍 Otro destino"]], "toca": "📍 Otro destino", "f": 0.15},
                {"de": "bot", "txt": "¿A qué destino va? Tocá una dirección:",
                 "botones": [["📍 Planta Principal", "📍 Planta San Martín"],
                             ["📍 Planta Tunuyán", "📍 Planta Luján"]], "toca": "📍 Planta Tunuyán", "f": 0.52},
                {"de": "bot", "txt": "Antes de emitir la guía, confirmá:\n👤 Chofer: JUAN PÉREZ\n🚛 TR21 con BA15, 6 ejes\n📍 Ripiera Luján → Planta Tunuyán\nhttps://maps.google.com/?q=RN40+Km+78",
                 "botones": [["✅ Sí, es así"]], "f": 0.85}],
     "voz": "Y algo nuevo. Si te cambian el viaje, no hace falta escribir nada: tocá Otro origen, u Otro destino, "
            "y elegí la dirección de la lista. El bot te vuelve a mostrar el viaje, con el link al mapa, "
            "para que lo confirmes."},
    {"tipo": "paso", "icono": "idea", "etiqueta": "Nuevo", "titulo": "¿Querés que el bot cambie algo?",
     "texto": "Escribí /mejora y contá qué querés. Le llega directo a Marcelo.",
     "charla": [{"de": "yo", "txt": "/mejora que me avise cuando sale la guía", "f": 0.45},
                {"de": "bot", "txt": "Recibido, se lo pasé a Marcelo.", "f": 0.8}],
     "voz": "Y algo nuevo: si querés que el bot haga algo distinto, escribí barra mejora, y contalo. Le llega directo a Marcelo."},
    {"tipo": "cierre", "fondo": "ciruela", "titulo": "¡Buen viaje!",
     "texto": "Si el bot tarda, esperá 1 o 2 minutos y no lo mandes de nuevo.",
     "voz": "Si el bot tarda, esperá uno o dos minutos, y no lo mandes de nuevo. ¡Buen viaje!"},
]

MENU_ADMIN = [("/estado", "Modo, guías de hoy y pedidos pendientes"), ("/flota", "Tractores, bateas y choferes"),
              ("/direcciones", "Las direcciones, con link al mapa"),
              ("/chofer", "Agregar o corregir chofer"), ("/tractor", "Agregar tractor"),
              ("/batea", "Agregar batea"), ("/conjunto", "Chofer de un tractor"), ("/baja", "Dar de baja una batea"),
              ("/deshacer", "Deshacer el último cambio"), ("/parejas", "Qué conjuntos registrar"),
              ("/pausa", "Pausar la emisión automática"), ("/seguir", "Reanudar la emisión automática"),
              ("/prueba", "Probar el sistema"), ("/pdf", "Los PDF de hoy que te faltan")]

# "ficha": cómo queda el camión después del comando (aparece en f). datos: [clase, texto]
# clases: tr (tractor), ba (batea), ej (ejes), ch (chofer), no (dado de baja).
# Sin parejas fijas (PR #33): la batea se dice en cada pedido, así que el tractor y la batea se cargan por separado.
MARCELO = [
    {"tipo": "portada", "fondo": "amarillo", "chip": "Hormiserv · para Marcelo", "titulo": "Tu panel de control",
     "texto": "Sumá choferes, camiones y bateas escribiéndole al bot. Por privado, en tu chat con él.",
     "chip2": "Solo vos ves estos comandos",
     "voz": "Marcelo, este video es para vos. Te muestro cómo cargar choferes, tractores y bateas, "
            "escribiéndole al bot por privado."},
    {"tipo": "paso", "icono": "menu", "etiqueta": "Primero", "titulo": "Tocá Menú",
     "texto": "Abajo a la izquierda. Ahí están todos tus comandos: no hace falta acordárselos.",
     "charla": [], "menu": {"f": 0.3, "items": MENU_ADMIN},
     "voz": "Abajo a la izquierda está el botón Menú. Ahí tenés todos tus comandos, así no tenés que acordártelos."},
    {"tipo": "paso", "numero": 1, "icono": "persona", "etiqueta": "Choferes", "titulo": "Sumar un chofer",
     "texto": "/chofer, el DNI y el nombre. Cuando él manda /alta, tocás Aprobar.",
     "ficha": {"tipo": "persona", "f": 0.4, "datos": [["ch", "JUAN PEREZ"], ["ej", "DNI 12345678"]]},
     "charla": [{"de": "yo", "txt": "/chofer 12345678 JUAN PEREZ", "f": 0.15},
                {"de": "bot", "txt": "✅ Chofer agregado: JUAN PEREZ (DNI 12345678). Ya puede darse de alta con /alta 12345678", "f": 0.35},
                {"de": "bot", "txt": "Alta pedida: JUAN PEREZ (DNI 12345678) desde la cuenta de Telegram «juanp». ¿La apruebo?",
                 "botones": ["✅ Aprobar", "❌ Rechazar"], "f": 0.72}],
     "voz": "Para sumar un chofer: barra chofer, el DNI, y el nombre. Después él manda su alta, "
            "a vos te llega el aviso, y tocás Aprobar."},
    {"tipo": "paso", "numero": 2, "icono": "lista", "etiqueta": "Bateas", "titulo": "Batea nueva",
     "texto": "/batea, el número interno y la patente. El bot te pregunta los ejes y vos tocás el botón.",
     "ficha": {"tipo": "batea", "f": 0.5, "datos": [["ba", "BA23 · AC456EF"], ["ej", "3 ejes"]]},
     "charla": [{"de": "yo", "txt": "/batea BA23 AC456EF", "f": 0.2},
                {"de": "bot", "txt": "¿Cuántos ejes tiene la batea BA23? Tocá uno o escribí el número.",
                 "botones": [["2 ejes", "3 ejes", "4 ejes"]], "toca": "3 ejes", "f": 0.4},
                {"de": "bot", "txt": "✅ Batea BA23 (AC456EF) cargada, 3 ejes.\nPara que salga como propio en la guía, cargalo también en Mis Camiones del sistema (si no, sale como terceros). Todo: /flota", "f": 0.5}],
     "voz": "Una batea nueva: barra batea, el número interno, y la patente. "
            "El bot te pregunta cuántos ejes tiene: tocá el botón. Nunca lo adivina, porque de los ejes sale el peso de la guía. "
            "Y para que la guía salga como propia, cargala también en Mis Camiones del sistema. Si no, sale como terceros."},
    {"tipo": "paso", "numero": 3, "icono": "camion", "etiqueta": "Tractores", "titulo": "Tractor nuevo",
     "texto": "/tractor, número, patente y ejes del tractor solo (2 o 3). Si querés, también su chofer. La batea no va acá.",
     "ficha": {"tipo": "tractor", "f": 0.62, "datos": [["tr", "TR40"], ["ej", "3 ejes"], ["ch", "Juan Perez"]]},
     "charla": [{"de": "yo", "txt": "/tractor TR40 AB123CD 3 Perez", "f": 0.22},
                {"de": "bot", "txt": "✅ Tractor agregado: TR40 (AB123CD) · 3 ejes (+3 de la batea = 6) · Juan Perez\n"
                                     "Para que salga como propio en la guía, cargalo también en Mis Camiones del sistema (si no, sale como terceros). Todo: /flota", "f": 0.55}],
     "voz": "Un tractor nuevo: barra tractor, el número, la patente, y los ejes del tractor solo, dos o tres. "
            "Y si querés, también su chofer. La batea no se carga acá: se dice en cada pedido."},
    {"tipo": "paso", "numero": 4, "icono": "ok", "etiqueta": "Choferes", "titulo": "Cambiar el chofer de un tractor",
     "texto": "/conjunto, el tractor y su chofer habitual. La batea ya no queda fija: el chofer la dice en cada pedido.",
     "ficha": {"tipo": "tractor", "f": 0.62, "datos": [["tr", "TR18"], ["ej", "2 ejes"], ["ch", "Juan Perez"]]},
     "charla": [{"de": "yo", "txt": "/conjunto TR18 Perez", "f": 0.25},
                {"de": "bot", "txt": "✅ Chofer del tractor: TR18 (AA111AA) · 2 ejes (+3 de la batea = 5) · Juan Perez\n"
                                     "Para que salga como propio en la guía, cargalo también en Mis Camiones del sistema (si no, sale como terceros). Todo: /flota", "f": 0.55}],
     "voz": "Si un tractor cambia de chofer habitual: barra conjunto, el tractor, y el chofer. "
            "Las bateas ya no quedan fijas con un tractor: el chofer dice la batea en cada pedido."},
    {"tipo": "paso", "numero": 5, "icono": "lista", "etiqueta": "Bateas", "titulo": "Batea vendida",
     "texto": "/baja y la batea (o su patente). Sale de la lista y de su conjunto.",
     "ficha": {"tipo": "baja", "f": 0.55, "datos": [["no", "BA09 · AE555EE"]]},
     "charla": [{"de": "yo", "txt": "/baja BA09", "f": 0.25},
                {"de": "bot", "txt": "✅ Batea BA09 dada de baja (y sacada de su conjunto). Todo: /flota", "f": 0.5}],
     "voz": "Si vendiste una batea: barra baja, y el número o la patente. Sale de la lista y de su conjunto."},
    {"tipo": "paso", "numero": 6, "icono": "lista", "etiqueta": "Para controlar", "titulo": "Ver toda la flota",
     "texto": "/flota sola te da los números. /flota tractores, bateas, choferes o todo, cada parte.",
     "charla": [{"de": "yo", "txt": "/flota", "f": 0.15},
                {"de": "bot", "txt": "Tractores: 4 · Bateas: 3 · Choferes: 7\n"
                                     "Para verlos: /flota tractores · /flota bateas · /flota choferes · /flota todo", "f": 0.32},
                {"de": "yo", "txt": "/flota tractores", "f": 0.52},
                {"de": "bot", "txt": "• TR18 (AA111AA) · 2 ejes (+3 de la batea = 5) · Juan Perez\n"
                                     "• TR21 (AB123CD) · 3 ejes (+3 de la batea = 6) · Pedro Gómez\n"
                                     "• TR40 (AE444EE) · 3 ejes (+3 de la batea = 6) · Juan Perez\n"
                                     "• VL11 (AD333DD) · 2 ejes, sin batea · Luis Díaz", "f": 0.7}],
     "voz": "Con barra flota ves todo junto: cada tractor, con sus ejes y su chofer. "
            "Y abajo las bateas, que van con cualquier tractor."},
    {"tipo": "paso", "numero": 7, "icono": "guia", "etiqueta": "Nuevo", "titulo": "Los PDF que te faltan",
     "texto": "/pdf solo: te manda los PDF de las guías de hoy que no te llegaron. Sin copiar números.",
     "charla": [{"de": "yo", "txt": "/pdf", "f": 0.3},
                {"de": "bot", "txt": "Te mando 2 PDF de hoy que te faltaban.", "f": 0.45},
                {"de": "bot", "pdf": "guia-6aec72b6.pdf", "f": 0.6},
                {"de": "bot", "pdf": "guia-6aec75fa.pdf", "f": 0.7}],
     "voz": "Y algo nuevo: mandá barra pdf, solo, y el bot te manda los PDF de las guías de hoy que no te llegaron. "
            "Sin copiar números."},
    {"tipo": "paso", "numero": 8, "icono": "idea", "etiqueta": "Nuevo", "titulo": "Pedidos de mejora",
     "texto": "Cuando alguien manda /mejora, te llega acá y queda anotado en GitHub.",
     "charla": [{"de": "bot", "txt": "💡 Pedido de mejora de JUAN PEREZ:\n«que me avise cuando sale la guía»\nAnotado en GitHub: …/issues/12", "f": 0.35}],
     "voz": "Cuando un chofer o una cantera pide un cambio con barra mejora, te llega acá, y queda anotado para hacerlo después."},
    {"tipo": "cierre", "fondo": "ciruela", "titulo": "¡Listo, Marcelo!",
     "texto": "Los comandos van siempre por privado al bot: en el grupo no los lee. ¿Te olvidaste de uno? Tocá Menú.",
     "voz": "Acordate: estos comandos van siempre por privado al bot, porque en el grupo no los lee. "
            "Y si te olvidás de alguno, tocá Menú."},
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


def escenas_y_voces(guion, tmp):
    """Narra cada escena y pasa las fracciones del guion a segundos reales."""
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
        if "buscar" in e:
            b = e["buscar"]
            e["buscar"] = {"texto": b["texto"], "desde": en(b["desde"]), "toca": en(b["toca"]), "hasta": en(b["hasta"])}
        if "ficha" in e:
            e["ficha"] = {"tipo": e["ficha"]["tipo"], "datos": e["ficha"]["datos"], "t": en(e["ficha"]["f"])}
        if "bloques" in e:
            e["bloques"] = [[a, b, en(f)] for a, b, f in e["bloques"]]
            e["ejemplo_t"] = en(e.pop("ejemplo_f"))
        escenas.append(e)
        audios.append((mp3, inicio + PRE))
        inicio += e["dur"]
    return escenas, audios


def capturar(nombre, escenas, cuadros):
    """Los cuadros van a disco, y recién después se llama a ffmpeg: Chromium y x264 juntos no entran
    en la memoria de una máquina chica, y el encoder se cae a mitad del video."""
    from playwright.sync_api import sync_playwright
    cuadros.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        nav = p.chromium.launch()
        page = nav.new_page(viewport={"width": 540, "height": 960}, device_scale_factor=2)
        page.goto((AQUI / "escenario.html").as_uri())
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(800)
        total = page.evaluate(f"cargar({json.dumps(escenas, ensure_ascii=False)})")
        for n in range(int(total * FPS)):
            page.evaluate(f"pintar({n / FPS})")
            (cuadros / f"{n:05d}.jpg").write_bytes(page.screenshot(type="jpeg", quality=92))
            if n % (FPS * 20) == 0:
                print(f"  {nombre}: cuadro {n // FPS} s de {total:.0f} s", flush=True)
        nav.close()
    return total


def codificar(cuadros, audios, total, salida):
    """Une los cuadros con las voces. -threads 2: cada hilo de x264 se guarda sus propios cuadros de
    1080x1920 en memoria, y con un hilo por núcleo la máquina se queda sin RAM."""
    cmd = ["ffmpeg", "-y", "-v", "error", "-framerate", str(FPS), "-i", str(cuadros / "%05d.jpg")]
    for mp3, _ in audios:
        cmd += ["-i", str(mp3)]
    filtros = "".join(f"[{k + 1}:a]adelay={int(t * 1000)}:all=1[a{k}];" for k, (_, t) in enumerate(audios))
    filtros += "".join(f"[a{k}]" for k in range(len(audios))) + f"amix=inputs={len(audios)}:normalize=0[a]"
    cmd += ["-filter_complex", filtros, "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-threads", "2", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "128k",
            "-t", f"{total:.2f}", "-movflags", "+faststart", str(salida)]
    if subprocess.run(cmd).returncode:
        raise SystemExit("ffmpeg falló")


def hacer(nombre, guion, salida):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        escenas, audios = escenas_y_voces(guion, tmp)
        total = capturar(nombre, escenas, tmp / "cuadros")
        codificar(tmp / "cuadros", audios, total, salida)
    print(f"Listo: {salida} ({total:.1f} s)")


def main():
    carpeta = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    carpeta.mkdir(parents=True, exist_ok=True)
    for nombre in sys.argv[2:] or list(VIDEOS):
        hacer(nombre, VIDEOS[nombre], carpeta / f"tutorial-{nombre}.mp4")


if __name__ == "__main__":
    main()
