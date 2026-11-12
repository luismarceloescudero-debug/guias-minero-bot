"""Arma los dos videos tutoriales del bot, con el mismo dibujo que el flyer "Guía Fácil".

- choferes: entrar con el link de Marcelo o el QR, la fórmula, pedir la guía (y confirmar el camión del último
  viaje), otro destino y /mejora. Sin comandos de admin.
- marcelo: el panel de Marcelo (menú, /chofer con el link, carga rápida /Equipo/Choferes y /Flota/Tractores,
  listas, chofer nuevo en el pedido, conjuntos probables, /baja, /direcciones y /cantera, ayudantes con
  /permiso, /qr e /invitar, /pdf y mejoras).

Cada escena se dibuja en escenario.html (el estilo del flyer con un celular igual a Telegram de Android;
Chromium con Playwright, 540x960 a escala 2 = 1080x1920),
con voz en off argentina (edge-tts, es-AR-TomasNeural) y se une con ffmpeg. Datos de ejemplo inventados.

Uso:  python docs/tutorial/hacer_videos.py <carpeta de salida> [choferes|marcelo]
Requiere: pip install playwright edge-tts qrcode  ·  python -m playwright install chromium  ·  ffmpeg en el PATH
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

# Textos del bot copiados de bot/flujo.py (_bienvenida, /start, _pedir_confirmacion, _confirmacion,
# _alta_por_chofer, _carga_masiva, _permiso, _qr...). Si cambian allá, cambiarlos acá.
def _empresa():
    """Nombre de la empresa de los choferes: sale de datos/flota.json (el código no nombra clientes)."""
    datos = Path(__file__).resolve().parents[2] / "datos"
    for f in ("flota.json", "flota.ejemplo.json"):
        if (datos / f).exists():
            nombre = (json.loads((datos / f).read_text(encoding="utf-8")).get("empresa") or {}).get("nombre")
            if nombre:
                return nombre
    return "TU EMPRESA"


EMPRESA = _empresa()
EMPRESA_CORTA = EMPRESA.split()[0].title()  # "ARIDOS EJEMPLO SA" -> "Aridos"
NOMBRE_BOT = f"Guías {EMPRESA_CORTA}"
LINK_QR = "https://t.me/mescudero_bot?start=alta"  # el mismo link que da /qr (no vence, sin datos de nadie)
BIENVENIDA_JUAN = (f"✅ Hola Juan, ya podés pedirnos guías a {EMPRESA}.\n"
                   "Pedila escribiendo acá, ej: guía a San Martín TR21 BA15\n"
                   "Las direcciones de las plantas, con link para abrirlas en el mapa: /direcciones")
START = (f"Hola! Soy el bot de guías de {EMPRESA}.\nPara darte de alta:\n"
         "• Chofer: /alta y tu DNI o CUIL, ej: /alta 12345678\n"
         "• Cantera o ripiera: /alta, el CUIT y la razón social, ej: /alta 30-12345678-9 ARIDOS EJEMPLO S.A.\n"
         "Después, los choferes piden la guía así: guía a San Martín TR21 BA15")
BOTONES_CONF = [["✅ Sí, es así"], ["👤 Otro chofer", "🚛 Otro conjunto"], ["📍 Otro origen", "📍 Otro destino"]]
MAPA_TUNUYAN = "https://www.google.com/maps/search/?api=1&query=RN40%20Km%2078%2C%20Tunuy%C3%A1n"
MAPA_SAN_MARTIN = "https://www.google.com/maps/search/?api=1&query=RN7%20Lateral%20Sur%20Km%201002"


def confirmar(destino, mapa, probable=False):
    return ("Hola Juan! Antes de emitir la guía, confirmá:\n👤 Chofer: JUAN PEREZ (DNI 12345678)\n"
            f"🚛 TR21 (AB123CD) con BA15 (AE111AE), 6 ejes\n📍 Ripiera Luján → {destino}\n{mapa}"
            + ("\n🔁 Es el conjunto de su último viaje: si cambió, tocá «Otro conjunto»." if probable else ""))


CHOFERES = [
    {"tipo": "portada", "fondo": "amarillo", "chip": f"{EMPRESA_CORTA} · para choferes",
     "titulo": "¡Pedí tu guía en 5 pasos!",
     "texto": "Con el celular, por Telegram. El bot hace la guía y te manda el link y el PDF. Así de fácil.",
     "chip2": "Bot: @mescudero_bot",
     "voz": f"¡Hola! Te muestro cómo pedir tu guía de {EMPRESA_CORTA} por Telegram. Son cinco pasos, y es muy fácil."},
    {"tipo": "paso", "numero": 1, "icono": "celu", "etiqueta": "Paso 1 de 5", "titulo": "Tocá tu link",
     "texto": "Marcelo te manda un link por Telegram (o te muestra tu QR). Tocalo y apretá INICIAR. Listo: ya estás adentro.",
     "otro": {"nombre": "Marcelo", "inicial": "M", "hasta": 0.4}, "iniciar": {"hasta": 0.56},
     "charla": [{"en": "otro", "de": "bot", "f": 0.06,
                 "txt": f"Hola Juan! Ya podés pedirnos guías a {EMPRESA} por Telegram. Tocá este link y apretá «Iniciar»:",
                 "link": "https://t.me/mescudero_bot?start=k7Qx2pLm9aZr", "toca_link": True},
                {"de": "yo", "txt": "/start", "f": 0.58},
                {"de": "bot", "txt": BIENVENIDA_JUAN, "f": 0.72}],
     "voz": "Paso uno. Marcelo te manda un link por Telegram, o te muestra tu QR. Tocalo, y en el bot apretá Iniciar. "
            "Listo: el bot te da la bienvenida, y ya podés pedir guías. No tenés que escribir nada más."},
    {"tipo": "paso", "numero": 2, "icono": "carnet", "etiqueta": "Paso 2 de 5", "titulo": "¿Sin link? Escaneá el QR",
     "texto": "Con la cámara del celu escaneá el QR del bot. Tocá INICIAR y mandá /alta y tu DNI. Una sola vez.",
     "ficha": {"tipo": "qr", "f": 0.0, "datos": [["qr", "Escaneá con la cámara"], ["ej", "@mescudero_bot"]]},
     "iniciar": {"hasta": 0.3},
     "charla": [{"de": "yo", "txt": "/start", "f": 0.32},
                {"de": "bot", "txt": START, "f": 0.42},
                {"de": "yo", "txt": "/alta 12345678", "f": 0.64},
                {"de": "bot", "txt": BIENVENIDA_JUAN, "f": 0.8}],
     "voz": "Paso dos, si no tenés el link. Escaneá este QR con la cámara del celular. Se abre el bot: tocá Iniciar, "
            "y mandá barra alta, y tu DNI. Se hace una sola vez. Si Marcelo ya te cargó, entrás directo."},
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
    {"tipo": "paso", "numero": 4, "icono": "ok", "etiqueta": "Paso 4 de 5", "titulo": "¿Sin el camión? Confirmá",
     "texto": "Si no decís tractor ni batea, el bot te propone los de tu último viaje. Si está bien, tocá Sí. Si cambió, Otro conjunto.",
     "charla": [{"de": "yo", "txt": "guía a Tunuyán", "f": 0.1},
                {"de": "bot", "txt": confirmar("Planta Tunuyán", MAPA_TUNUYAN, probable=True),
                 "botones": BOTONES_CONF, "f": 0.3},
                {"de": "yo", "txt": "✅ Sí, es así", "f": 0.86}],
     "voz": "Paso cuatro. Si pedís la guía sin decir el tractor ni la batea, por ejemplo: guía a Tunuyán, "
            "el bot te propone el camión de tu último viaje, y te pregunta. Si está bien, tocá Sí. "
            "Si cambiaste de camión, tocá Otro conjunto. Y si maneja otro, Otro chofer."},
    {"tipo": "paso", "numero": 5, "icono": "guia", "etiqueta": "Paso 5 de 5", "titulo": "¡Llegó tu guía!",
     "texto": "Te llega el link y el PDF de la guía. Guardalo y mostralo en el control cuando te lo pidan.",
     "charla": [{"de": "bot", "guia": True, "f": 0.25}],
     "voz": "Paso cinco. ¡Llegó tu guía! Te llega el link y el PDF. Guardalo, y mostralo en el control cuando te lo pidan."},
    {"tipo": "paso", "icono": "lista", "etiqueta": "Además", "titulo": "¿Te cambian el viaje?",
     "texto": "Tocá Otro origen u Otro destino y elegí la dirección de la lista. No hace falta escribirla: "
               "el bot te manda el link al mapa.",
     "charla": [{"de": "bot", "txt": confirmar("Planta San Martín", MAPA_SAN_MARTIN),
                 "botones": BOTONES_CONF, "toca": "📍 Otro destino", "f": 0.12},
                {"de": "bot", "txt": "¿A qué destino va? Tocá una dirección:",
                 "botones": [["📍 Planta Principal", "📍 Planta San Martín"],
                             ["📍 Planta Tunuyán", "📍 Planta Luján"]], "toca": "📍 Planta Tunuyán", "f": 0.5},
                {"de": "bot", "txt": confirmar("Planta Tunuyán", MAPA_TUNUYAN),
                 "botones": [["✅ Sí, es así"]], "f": 0.84}],
     "voz": "Si te cambian el viaje, no hace falta escribir nada: tocá Otro origen, u Otro destino, "
            "y elegí la dirección de la lista. El bot te vuelve a mostrar el viaje, con el link al mapa, "
            "para que lo confirmes."},
    {"tipo": "paso", "icono": "idea", "etiqueta": "Además", "titulo": "¿Querés que el bot cambie algo?",
     "texto": "Escribí /mejora y contá qué querés. Le llega directo a Marcelo.",
     "charla": [{"de": "yo", "txt": "/mejora que me avise cuando sale la guía", "f": 0.45},
                {"de": "bot", "txt": "Recibido, se lo pasé a Marcelo.", "f": 0.8}],
     "voz": "Y si querés que el bot haga algo distinto, escribí barra mejora, y contalo. Le llega directo a Marcelo."},
    {"tipo": "cierre", "fondo": "ciruela", "titulo": "¡Buen viaje!",
     "texto": "Si el bot tarda, esperá 1 o 2 minutos y no lo mandes de nuevo.",
     "voz": "Si el bot tarda, esperá uno o dos minutos, y no lo mandes de nuevo. ¡Buen viaje!"},
]

# El menú real del admin (el que el bot carga en Telegram): [comando, descripción].
MENU_ADMIN = [("/" + c, d) for c, d in [
    ("start", "Cómo usar el bot"), ("alta", "Darte de alta: /alta y tu DNI (o CUIT y razón social)"),
    ("id", "Ver tu ID de Telegram"), ("mejora", "Pedir un cambio en el bot: /mejora y qué querés"),
    ("direcciones", "Las direcciones de las plantas, con link al mapa"),
    ("estado", "Modo, guías de hoy y pedidos pendientes"),
    ("flota", "Ver la flota: /flota tractores · bateas · choferes · todo"),
    ("chofer", "Agregar o corregir chofer: /chofer DNI NOMBRE APELLIDO"),
    ("tractor", "Agregar tractor: /tractor TR40 AB123CD 3 Torres"),
    ("batea", "Agregar batea: /batea BA23 AB123CD (te pregunto los ejes)"),
    ("conjunto", "Chofer de un tractor: /conjunto TR18 Torres"), ("baja", "Dar de baja una batea: /baja BA14"),
    ("deshacer", "Deshacer el último cambio de flota"),
    ("parejas", "Qué conjuntos conviene registrar: /parejas 3 meses"),
    ("pausa", "Pausar la emisión automática"), ("seguir", "Reanudar la emisión automática"),
    ("prueba", "Probar el sistema (con un pedido: guía REAL)"),
    ("pdf", "Los PDF de hoy que te faltan (o /pdf ID o link)"),
    ("permiso", "Dar permisos a un ayudante: /permiso Torres chofer alta"), ("permisos", "Quién ayuda y con qué"),
    ("invitar", "Link nuevo para un chofer: /invitar Pepe"), ("qr", "QR del bot para imprimir (no vence)")]]

PEPE_CARGADO = ("✅ Chofer agregado: PEPE HONGUITO (DNI 14256389) y con el alta aprobada.\n"
                "Mandale su link con el botón o mostrale el QR que te mando abajo: lo toca o lo escanea, "
                "aprieta «Iniciar» y queda adentro.")


def qr_de(nombre, dni, codigo, f):
    """La foto con el QR del link personal que el bot manda después de cargar a un chofer (_mandar_qrs)."""
    link = f"https://t.me/mescudero_bot?start={codigo}"
    return {"de": "bot", "foto": link, "f": f, "link": link,
            "txt": f"QR de {nombre}: que lo escanee con el celular, toque «Iniciar» y queda adentro. "
                   f"Sirve una sola vez (si se pierde: /invitar {dni})."}
BOTONES_PEPE = [["📨 Mandarle el link a Pepe Honguito"], ["📢 Avisar en el grupo"]]
MIS_CAMIONES = ("\nPara que salga como propio en la guía, cargalo también en Mis Camiones del sistema "
                "(si no, sale como terceros). Todo: /flota")

# "ficha": cómo queda el camión después del comando (aparece en f). datos: [clase, texto]
# clases: tr (tractor), ba (batea), ej (ejes), ch (chofer), no (dado de baja), qr.
# Sin parejas fijas (PR #33) y con conjuntos probables (PR #52): el camión sale del último viaje del chofer.
MARCELO = [
    {"tipo": "portada", "fondo": "amarillo", "chip": f"{EMPRESA_CORTA} · para Marcelo", "titulo": "Tu panel de control",
     "texto": "Sumá choferes, camiones, direcciones y ayudantes escribiéndole al bot. Por privado, en tu chat con él.",
     "chip2": "Solo vos ves estos comandos",
     "voz": "Marcelo, este video es para vos. Te muestro cómo cargar choferes, camiones, direcciones y ayudantes, "
            "y cómo invitar a los choferes, escribiéndole al bot por privado."},
    {"tipo": "paso", "icono": "menu", "etiqueta": "Primero", "titulo": "Tocá Menú",
     "texto": "Abajo a la izquierda. Ahí están todos tus comandos: no hace falta acordárselos.",
     "charla": [], "menu": {"f": 0.3, "items": MENU_ADMIN},
     "voz": "Abajo a la izquierda está el botón Menú. Ahí tenés todos tus comandos, así no tenés que acordártelos."},
    {"tipo": "paso", "numero": 1, "icono": "persona", "etiqueta": "Choferes", "titulo": "Sumar un chofer",
     "texto": "/chofer, el DNI y el nombre: ya queda con el alta aprobada. Mandale el link con el botón o mostrale su QR.",
     "ficha": {"tipo": "persona", "f": 0.3, "datos": [["ch", "PEPE HONGUITO"], ["ej", "DNI 14256389"]]},
     "charla": [{"de": "yo", "txt": "/chofer 14256389 PEPE HONGUITO", "f": 0.1},
                {"de": "bot", "txt": PEPE_CARGADO, "botones": BOTONES_PEPE,
                 "toca": "📨 Mandarle el link a Pepe Honguito", "f": 0.26},
                qr_de("Pepe Honguito", "14256389", "k7Qx2pLm9aZr", 0.52),
                {"de": "bot", "txt": "Alta por link: Pepe Honguito entró con la cuenta de Telegram «pepeh».", "f": 0.86}],
     "voz": "Para sumar un chofer: barra chofer, el DNI, y el nombre. Ya queda con el alta aprobada. "
            "Tocá el botón Mandarle el link, y elegí su chat. O mostrale el QR que te manda el bot, para que lo escanee. "
            "Cuando él aprieta Iniciar, queda adentro, y a vos te llega el aviso."},
    {"tipo": "paso", "numero": 2, "icono": "lista", "etiqueta": "Carga rápida", "titulo": "Muchos choferes de una vez",
     "texto": "/Equipo/Choferes y abajo uno por renglón: DNI y nombre. De cada uno te llega el botón con su link y su QR.",
     "charla": [{"de": "yo", "txt": "/Equipo/Choferes\n14256389 PEPE HONGUITO\n20111222 RAUL TORRES", "f": 0.12},
                {"de": "bot", "txt": "✅ 2 choferes cargados:\n• 14256389 PEPE HONGUITO\n• 20111222 RAUL TORRES\n\n"
                                     "Todos con el alta aprobada: ya están en condiciones de pedir guías. Mandale a "
                                     "cada uno su link con los botones de abajo o mostrale su QR (te los mando abajo): "
                                     "lo toca o lo escanea, aprieta «Iniciar» y queda adentro. Si algo quedó mal: "
                                     "/deshacer borra la lista entera.",
                 "botones": [["📨 Mandarle el link a Pepe Honguito"], ["📨 Mandarle el link a Raul Torres"],
                             ["📢 Avisar en el grupo"]], "toca": "📢 Avisar en el grupo", "f": 0.3},
                qr_de("Pepe Honguito", "14256389", "k7Qx2pLm9aZr", 0.6),
                qr_de("Raul Torres", "20111222", "Fw3nB8sYq1Tc", 0.7)],
     "voz": "¿Son varios? Escribí barra equipo, barra choferes, y abajo un chofer por renglón: el DNI y el nombre. "
            "Los carga a todos juntos. Con Avisar en el grupo, el bot los saluda en el grupo de choferes. "
            "Y de cada uno te llega el botón con su link, y su QR."},
    {"tipo": "paso", "numero": 3, "icono": "camion", "etiqueta": "Carga rápida", "titulo": "Tractores y bateas",
     "texto": "/Flota/Tractores o /Flota/Bateas y un renglón por cada uno: número, patente y ejes. De a uno: /tractor o /batea.",
     "ficha": {"tipo": "tractor", "f": 0.45, "datos": [["tr", "TR32"], ["ej", "3 ejes"]]},
     "charla": [{"de": "yo", "txt": "/Flota/Tractores\nTR32 AF878MF 3\nTR33 AG111GG 2", "f": 0.15},
                {"de": "bot", "txt": "✅ 2 tractores cargados:\n"
                                     "• TR32 (AF878MF) · 3 ejes (+3 de la batea = 6) · sin chofer\n"
                                     "• TR33 (AG111GG) · 2 ejes (+3 de la batea = 5) · sin chofer\n\n"
                                     "Si algo quedó mal: /deshacer borra la lista entera. Todo: /flota tractores",
                 "f": 0.42}],
     "voz": "Con los camiones, igual: barra flota, barra tractores, y un renglón por cada uno: el número, la patente, "
            "y los ejes. Las bateas, con barra flota, barra bateas. Los ejes van siempre, porque de ahí sale el peso "
            "de la guía. Y si cargaste algo mal, barra deshacer borra la lista entera."},
    {"tipo": "paso", "numero": 4, "icono": "lista", "etiqueta": "Para controlar", "titulo": "Las listas",
     "texto": "Solos, sin renglones, te dan la lista: los choferes con DNI y nombre, y si ya entraron al bot.",
     "charla": [{"de": "yo", "txt": "/Equipo/Choferes", "f": 0.12},
                {"de": "bot", "txt": "• 12345678 JUAN PEREZ · TR21\n"
                                     "• 14256389 PEPE HONGUITO · sin tractor · alta lista, falta su /alta\n"
                                     "• 30999888 LUIS DIAZ · VL11 · sin Telegram", "f": 0.3},
                {"de": "yo", "txt": "/Flota/Tractores", "f": 0.56},
                {"de": "bot", "txt": "• TR18 (AA111AA) · 2 ejes (+3 de la batea = 5) · Raul Torres\n"
                                     "• TR21 (AB123CD) · 3 ejes (+3 de la batea = 6) · Juan Perez\n"
                                     "• TR32 (AF878MF) · 3 ejes (+3 de la batea = 6) · sin chofer\n"
                                     "• VL11 (AD333DD) · 2 ejes, sin batea · Luis Diaz", "f": 0.72}],
     "voz": "Solos, sin nada abajo, te dan la lista. Barra equipo, barra choferes: cada chofer con su DNI, "
            "su tractor, y si ya entró al bot. Y barra flota, barra tractores: cada tractor con sus ejes, "
            "y quién lo manejó último."},
    {"tipo": "paso", "numero": 5, "icono": "globo", "etiqueta": "Pedidos", "titulo": "Chofer nuevo en tu pedido",
     "texto": "Pedí la guía con su nombre y DNI: el bot lo carga solo y hace la guía.",
     "charla": [{"de": "yo", "txt": "guia a San Martin, Pepe Honguito 14256389 TR32 BA20", "f": 0.1},
                {"de": "bot", "txt": PEPE_CARGADO, "botones": BOTONES_PEPE, "toca": False, "f": 0.5},
                qr_de("Pepe Honguito", "14256389", "k7Qx2pLm9aZr", 0.58),
                {"de": "bot", "guia": {"chofer": "PEPE HONGUITO", "tr": "TR32", "ba": "BA20"}, "f": 0.7}],
     "voz": "¿Un chofer nuevo tiene que salir ya? Pedí la guía con su nombre y su DNI: guía a San Martín, "
            "Pepe Honguito, el DNI, te erre treinta y dos, be a veinte. El bot lo carga solo, y hace la guía."},
    {"tipo": "paso", "numero": 6, "icono": "ok", "etiqueta": "Conjuntos", "titulo": "El camión sale del último viaje",
     "texto": "Si el chofer no dice tractor ni batea, el bot le propone los de su último viaje. /conjunto, solo si nunca viajó.",
     "ficha": {"tipo": "tractor", "f": 0.7, "datos": [["tr", "TR18"], ["ej", "2 ejes"], ["ch", "Raul Torres"]]},
     "charla": [{"de": "yo", "txt": "/conjunto TR18 Torres", "f": 0.58},
                {"de": "bot", "txt": "✅ Chofer del tractor: TR18 (AA111AA) · 2 ejes (+3 de la batea = 5) · Raul Torres"
                                     + MIS_CAMIONES, "f": 0.7}],
     "voz": "Los conjuntos ya no son fijos. Si un chofer pide sin decir el tractor ni la batea, el bot le propone "
            "los de su último viaje, y él confirma, o toca Otro conjunto. "
            "Barra conjunto queda para un chofer que todavía no hizo ningún viaje."},
    {"tipo": "paso", "numero": 7, "icono": "lista", "etiqueta": "Bateas", "titulo": "Batea vendida",
     "texto": "/baja y la batea (o su patente). Sale de la lista.",
     "ficha": {"tipo": "baja", "f": 0.55, "datos": [["no", "BA09 · AE555EE"]]},
     "charla": [{"de": "yo", "txt": "/baja BA09", "f": 0.25},
                {"de": "bot", "txt": "✅ Batea BA09 dada de baja (y sacada de su conjunto). Todo: /flota", "f": 0.5}],
     "voz": "Si vendiste una batea: barra baja, y el número o la patente. Sale de la lista."},
    {"tipo": "paso", "numero": 8, "icono": "lista", "etiqueta": "Lugares", "titulo": "Destinos y canteras",
     "texto": "/direcciones Nombre; dirección, departamento. /cantera, el CUIT y la razón social.",
     "charla": [{"de": "yo", "txt": "/direcciones Obra Maipú; Ruta 60 Km 5, Maipú", "f": 0.1},
                {"de": "bot", "txt": "✅ Dirección cargada: Obra Maipú — Ruta 60 Km 5, Maipú, Mendoza (depto. Maipú).\n"
                                     "https://www.google.com/maps/search/?api=1&query=Ruta%2060%20Km%205%2C%20Maip%C3%BA%2C%20Mendoza\n"
                                     "Los choferes la nombran: obra maipu, maipu. Ojo: hasta que haya una guía a ese "
                                     "lugar, la primera te la consulto para hacerla a mano (el bot copia los datos de "
                                     "la última guía).", "f": 0.3},
                {"de": "yo", "txt": "/cantera 30-71234567-1 FRETTES HNOS S.A.", "f": 0.6},
                {"de": "bot", "txt": "✅ Cantera cargada: FRETTES HNOS S.A. (CUIT 30-71234567-1). Los choferes la "
                                     "nombran: frettes. Cuando la cantera mande /alta 30-71234567-1 FRETTES HNOS S.A., "
                                     "entra sin que la apruebes.", "f": 0.78}],
     "voz": "Un destino nuevo: barra direcciones, el nombre, punto y coma, y la dirección con el departamento. "
            "El bot arma el link al mapa. Y una cantera: barra cantera, el CUIT, y la razón social. "
            "Cuando la cantera se da de alta, entra sin que la apruebes."},
    {"tipo": "paso", "numero": 9, "icono": "persona", "etiqueta": "Ayudantes", "titulo": "Que alguien te ayude",
     "texto": "/permiso, el chofer y qué puede hacer (o todo). /permisos te dice quién ayuda y con qué.",
     "charla": [{"de": "yo", "txt": "/permiso Torres chofer tractor alta", "f": 0.12},
                {"de": "bot", "txt": "✅ Raul Torres puede usar: alta, chofer, tractor.\n"
                                     "La lista: /permisos · Sacárselos: /permiso Torres nada", "f": 0.3},
                {"de": "yo", "txt": "/permisos", "f": 0.6},
                {"de": "bot", "txt": "Ayudantes:\n• Raul Torres (ID 5012345678): alta, chofer, tractor", "f": 0.72}],
     "voz": "Si alguien te ayuda con la carga: barra permiso, su nombre, y lo que puede hacer: chofer, tractor, "
            "alta, o todo. Tiene que estar dado de alta en el bot. Con barra permisos ves quién ayuda y con qué. "
            "Y cuando un ayudante carga algo, a vos te llega el aviso."},
    {"tipo": "paso", "numero": 10, "icono": "celu", "etiqueta": "Invitaciones", "titulo": "El QR para imprimir",
     "texto": "/qr te da el QR del bot: no vence. /invitar y el nombre, un link nuevo. A las 19 te recuerda quién no entró.",
     "charla": [{"de": "yo", "txt": "/qr", "f": 0.1},
                {"de": "bot", "foto": True, "f": 0.24,
                 "txt": f"Escaneá para pedir guías a {EMPRESA} por Telegram. Se abre el bot: tocá «Iniciar» y "
                        "mandá /alta y tu DNI. No vence.", "link": LINK_QR}],
     "voz": "Para el que no tiene el link: barra qr te da el QR del bot. Imprimilo y pegalo donde lo vean: no vence. "
            "Si alguien perdió su link, barra invitar y su nombre le hace uno nuevo. "
            "Y en el resumen de las siete de la tarde, el bot te recuerda quién todavía no entró."},
    {"tipo": "paso", "numero": 11, "icono": "guia", "etiqueta": "PDF", "titulo": "Los PDF que te faltan",
     "texto": "/pdf solo: te manda los PDF de las guías de hoy que no te llegaron. Sin copiar números.",
     "charla": [{"de": "yo", "txt": "/pdf", "f": 0.3},
                {"de": "bot", "txt": "Te mando 2 PDF de hoy que te faltaban.", "f": 0.45},
                {"de": "bot", "pdf": "guia-6aec72b6.pdf", "f": 0.6},
                {"de": "bot", "pdf": "guia-6aec75fa.pdf", "f": 0.7}],
     "voz": "Mandá barra pdf, solo, y el bot te manda los PDF de las guías de hoy que no te llegaron. "
            "Sin copiar números."},
    {"tipo": "paso", "numero": 12, "icono": "idea", "etiqueta": "Mejoras", "titulo": "Pedidos de mejora",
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
        for m in e["charla"]:  # "foto": un link = el QR de ese link (True = el QR general del bot)
            if isinstance(m.get("foto"), str):
                m["foto"] = qr_svg(m["foto"])
        if "menu" in e:
            e["menu"] = {"t": en(e["menu"]["f"]), "items": e["menu"]["items"]}
        if "buscar" in e:
            b = e["buscar"]
            e["buscar"] = {"texto": b["texto"], "desde": en(b["desde"]), "toca": en(b["toca"]), "hasta": en(b["hasta"])}
        for clave in ("otro", "iniciar"):  # chat con Marcelo antes del bot, y el botón INICIAR
            if clave in e:
                e[clave] = dict(e[clave], hasta=en(e[clave]["hasta"]))
        if "ficha" in e:
            e["ficha"] = {"tipo": e["ficha"]["tipo"], "datos": e["ficha"]["datos"], "t": en(e["ficha"]["f"])}
        if "bloques" in e:
            e["bloques"] = [[a, b, en(f)] for a, b, f in e["bloques"]]
            e["ejemplo_t"] = en(e.pop("ejemplo_f"))
        escenas.append(e)
        audios.append((mp3, inicio + PRE))
        inicio += e["dur"]
    return escenas, audios


def qr_svg(texto):
    """Un QR de verdad (se puede escanear del video), en SVG con un cuadradito por módulo."""
    import qrcode
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(texto)
    qr.make(fit=True)
    m = qr.get_matrix()
    puntos = "".join(f"M{x} {y}h1v1h-1z" for y, fila in enumerate(m) for x, negro in enumerate(fila) if negro)
    return (f'<svg viewBox="0 0 {len(m)} {len(m)}" shape-rendering="crispEdges">'
            f'<rect width="{len(m)}" height="{len(m)}" fill="#fff"/><path d="{puntos}" fill="#1b1b1b"/></svg>')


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
        page.evaluate(f"QR_SVG = {json.dumps(qr_svg(LINK_QR))}")
        page.evaluate(f"ponerNombreBot({json.dumps(NOMBRE_BOT, ensure_ascii=False)})")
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
