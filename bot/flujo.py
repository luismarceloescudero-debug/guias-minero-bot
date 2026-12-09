"""Flujo del bot: altas, pedidos (privado o grupo), confirmación del conjunto, emisión y canteras de terceros."""
import hashlib
import json
import re
import secrets
import sys
import time
import urllib.parse
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import auditoria as AU
from . import guia as G
from .pedidos import (RE_PATENTE, Pedido, alias_de_razon_social, aplicar_cambios, ejes_batea, chofer_mencionado, chofer_por_dni, cuit_valido, dueño_habitual, tractores_de,
                      formatear_cuit, interpretar, leer_identificacion, normalizar)
from .sistema import ErrorSistema

# Segundos que puede usar un toque de "Reenviar avisos a la app": la corrida de GitHub se corta a los 5 min y
# cada aviso tarda 1-2 s (hasta 8 si la app no contesta). Lo que no entra queda para el próximo toque.
TIEMPO_REENVIO = 90

EN_CHARLA = ("confirmar", "esperando_conjunto", "esperando_destino", "esperando_chofer", "esperando_depto")  # esperando al que pidió
ESPERANDO = EN_CHARLA + ("consultar_admin",)
ESPERA_BOTON = "⏳ En proceso… aguardá"  # el botón que pone el Worker al tocar otro (igual en worker.js)
GUIAS_DIA_ESTADISTICA = 15  # más guías que esto en un día se marca en el resumen como estadística
AYUDA_ALTA = ("Para darte de alta:\n"
              "• Chofer: /alta y tu DNI o CUIL, ej: /alta 12345678\n"
              "• Cantera o ripiera: /alta, el CUIT y la razón social, ej: /alta 30-12345678-9 ARIDOS EJEMPLO S.A.")
AYUDA_MEJORA = "¿Querés que el bot haga algo distinto? Mandá /mejora y contalo, ej: /mejora que me avise cuando sale la guía"
AYUDA_MAPAS = "Las direcciones de las plantas, con link para abrirlas en el mapa: /direcciones"
AYUDA_ADMIN = ("Comandos: /estado /pausa /seguir /prueba (con un pedido atrás, ej. /prueba guía a Tunuyán TR32 Martinez, emite una guía REAL al instante) /resumen (con fecha: /resumen ayer, /resumen 25/11)\n"
               "Propios: /flota · /chofer 30123456 JUAN PEREZ · /conjunto TR18 Torres (chofer del tractor) · "
               "/batea BA23 AB123CD (te pregunto los ejes) · /baja BA14 · "
               "/tractor TR40 AB123CD 3 (ejes del tractor; y si querés, el chofer: /tractor TR40 AB123CD 3 Torres)\n"
               "/flota sola da los números; /flota tractores · /flota bateas · /flota choferes · /flota todo\n"
               "/deshacer borra el último cambio de flota (si cargaste algo mal)\n"
               "/parejas dice qué conjuntos tractor+batea hicieron más viajes (ej. /parejas 6 meses)\n"
               "Pedidos de cambios al bot: /mejora y el texto (lo puede mandar cualquiera dado de alta; "
               "te llega a vos y queda anotado en GitHub).\n"
               "PDF: /pdf solo te reenvía los de hoy que no te llegaron; /pdf <ID, link o los últimos 6 del ID> uno en particular\n"
               "/auditoria cuenta las guías (bot y página de Minería) y qué entrega falló: /auditoria (7 días), "
               "/auditoria 30, /auditoria 27/11; con botón para reenviar a la app de equipos lo que no llegó\n"
               "Para probar vos mismo: /alta <DNI de la lista> (hacés de chofer) y "
               "/alta <CUIT> <razón social> (hacés de cantera, ej. Frettes).\n"
               "En un grupo: agregame y mandá /grupo ahí.\n"
               "Carga rápida: /Equipo/Choferes, /Flota/Tractores o /Flota/Bateas con una línea por cada uno "
               "(14256389 PEPE HONGUITO · TR32 AF878MF 3 · BA20 AE933RF 3); solos, dan la lista. Los choferes quedan "
               "con el alta aprobada. En tu pedido, un chofer nuevo con nombre y DNI se carga solo "
               "(guia a San Martin, Pepe Honguito 14256389 TR32 BA20).\n"
               "/direcciones Obra Maipú; Ruta 60 Km 5, Maipú (destino nuevo) · /cantera 30-12345678-9 FRETTES HNOS S.A.\n"
               "Ayudantes: /permiso Torres todo · /permiso Torres chofer tractor alta · /permiso Torres nada · "
               "/permisos (la lista). Al ayudante se lo nombra si ya está dado de alta, o con su ID de Telegram "
               "(lo ve mandándome /id).")
AYUDA_PERMISO = ("Así: /permiso <quién> <qué>\n"
                 "• quién: el nombre o DNI de un chofer dado de alta, o el ID de Telegram (el ayudante lo ve con /id)\n"
                 "• qué: todo, nada, o algunos de: {}\n"
                 "Ej: /permiso Torres chofer tractor batea alta · /permiso 123456789 todo · /permiso Torres nada")
# Menú de Telegram (botón «Menú» al lado de donde se escribe). Los de todos, y los del admin solo en su chat.
MENU_TODOS = [("start", "Cómo usar el bot"),
              ("alta", "Darte de alta: /alta y tu DNI (o CUIT y razón social)"),
              ("id", "Ver tu ID de Telegram"),
              ("mejora", "Pedir un cambio en el bot: /mejora y qué querés"),
              ("direcciones", "Las direcciones de las plantas, con link al mapa")]
MENU_ADMIN = MENU_TODOS + [("estado", "Modo, guías de hoy y pedidos pendientes"),
                           ("flota", "Ver la flota: /flota tractores · bateas · choferes · todo"),
                           ("chofer", "Agregar o corregir chofer: /chofer DNI NOMBRE APELLIDO"),
                           ("tractor", "Agregar tractor: /tractor TR40 AB123CD 3 Torres"),
                           ("batea", "Agregar batea: /batea BA23 AB123CD (te pregunto los ejes)"),
                           ("conjunto", "Chofer de un tractor: /conjunto TR18 Torres"),
                           ("baja", "Dar de baja una batea: /baja BA14"),
                           ("deshacer", "Deshacer el último cambio de flota"),
                           ("parejas", "Qué conjuntos conviene registrar: /parejas 3 meses"),
                           ("pausa", "Pausar la emisión automática"),
                           ("seguir", "Reanudar la emisión automática"),
                           ("prueba", "Probar el sistema (con un pedido: guía REAL)"),
                           ("pdf", "Los PDF que te faltan (o /pdf ID, link o los últimos 6 del ID)"),
                           ("auditoria", "Contar guías y errores: /auditoria 30 o /auditoria 27/11")]
# Permisos que Marcelo puede dar a un ayudante: cada uno habilita esos comandos. "alta" es aprobar las
# altas de choferes y canteras (le llegan los pedidos con los botones). /permiso es solo de Marcelo.
PERMISOS = {"alta": (), "chofer": ("/chofer", "/choferes", "/invitar", "/qr"), "tractor": ("/tractor", "/tractores"),
            "batea": ("/batea", "/bateas"), "baja": ("/baja",), "conjunto": ("/conjunto",),
            "flota": ("/flota",), "deshacer": ("/deshacer",), "parejas": ("/parejas",), "estado": ("/estado",),
            "pausa": ("/pausa", "/seguir"), "pdf": ("/pdf",), "prueba": ("/prueba",), "auditoria": ("/auditoria",),
            "direcciones": (), "cantera": ()}  # /direcciones con datos y /cantera con datos: cargar
PERMISO_DE = {c: k for k, cmds in PERMISOS.items() for c in cmds}
MENU_ADMIN = MENU_ADMIN + [("permiso", "Dar permisos a un ayudante: /permiso Torres chofer alta"),
                           ("permisos", "Quién ayuda y con qué"),
                           ("invitar", "Link nuevo para un chofer: /invitar Pepe"),
                           ("qr", "QR del bot para imprimir (no vence)")]
# QR del bot (no vence: es el link al bot, sin datos de nadie). Telegram baja la imagen de este servicio.
QR_SERVICIO = "https://api.qrserver.com/v1/create-qr-code/?size=600x600&margin=20&data="
PALABRAS_DE_ALTA = {"CON", "SIN", "BATEA", "CHOFER", "EJES", "EJE", "DNI", "DE", "Y", "VA", "LO", "MANEJA"}
DEPTOS_MZA = ("Capital", "Godoy Cruz", "Guaymallén", "Las Heras", "Lavalle", "Luján de Cuyo",
              "Maipú", "San Martín", "Junín", "Rivadavia", "San Rafael", "General Alvear", "Malargüe")


def hoy_art():
    return datetime.now(G.ART).strftime("%Y-%m-%d")


class Estado:
    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self.d = {"offset": 0, "pausa": False, "choferes": {}, "altas": {}, "pedidos": {},
                  "canteras": {}, "altas_cantera": {}, "grupos": [], "emitidas": {"fecha": "", "n": 0},
                  "flota_cambios": [], "flota_pend": {},
                  "permisos": {},          # ayudantes: {uid: {"nombre": ..., "permisos": [...]}}
                  "altas_listas": {},      # DNIs cargados con /chofer: su primer /alta entra sin aprobación
                  "altas_sin_lista": {}}   # /alta con un DNI que no estaba: {dni: {"uid", "chat"}}
        if self.ruta.exists():
            self.d.update(json.loads(self.ruta.read_text(encoding="utf-8")))

    def guardar(self):
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.ruta)

    def podar(self, dias=60):
        """Los pedidos viejos se borran: el estado entero viaja a la rama `estado` en cada corrida y, sin
        esto, crece para siempre. Se conserva el último pedido emitido de cada tractor (lo usa la
        sugerencia de batea)."""
        corte = (datetime.now(G.ART) - timedelta(days=dias)).isoformat()
        ultimos = {}
        for k, p in self.d["pedidos"].items():
            if p.get("estado") == "emitida" and p.get("tractor"):
                viejo = ultimos.get(p["tractor"])
                if not viejo or p["creado"] > self.d["pedidos"][viejo]["creado"]:
                    ultimos[p["tractor"]] = k
        guardar = set(ultimos.values())
        quedan = {k: p for k, p in self.d["pedidos"].items() if p["creado"] >= corte or k in guardar}
        borrados = len(self.d["pedidos"]) - len(quedan)
        self.d["pedidos"] = quedan
        return borrados

    def emitidas_hoy(self):
        e = self.d["emitidas"]
        return e["n"] if e["fecha"] == hoy_art() else 0

    def sumar_emitida(self):
        n = self.emitidas_hoy() + 1
        self.d["emitidas"] = {"fecha": hoy_art(), "n": n}


class Bot:
    def __init__(self, tg, sistema, flota, estado, admin_id, emitir=False, ensayo=False, diferido_min=60,
                 github=None, aviso_app=None):
        self.tg, self.sistema, self.estado = tg, sistema, estado
        self.aviso_app = aviso_app  # app de equipos HSV (Fase 3): se le avisa cada guía emitida; None = no avisa
        self.github = github  # para anotar los /mejora como issues; None = solo se le avisa al admin
        self.flota_base = flota
        self.flota = aplicar_cambios(flota, estado.d["flota_cambios"])
        self.admin = int(admin_id)
        self.emitir = emitir
        # Ensayo: una sola guía real con el movimiento diferido, que se vuelve a editar en cada prueba
        self.ensayo, self.diferido_min = ensayo, diferido_min

    # ---------- entrada ----------


    @property
    def empresa(self):
        """La empresa para la que se emiten las guías: sale de flota["empresa"], nunca del código."""
        return ((self.flota.get("empresa") or {}).get("nombre") or "la empresa").strip()

    def _cuit_empresa(self):
        cuit = ((self.flota.get("empresa") or {}).get("cuit") or "").strip()
        return f" (CUIT {cuit})" if cuit else ""
    def procesar(self, update):
        if "callback_query" in update:
            self._boton(update["callback_query"])
        elif "message" in update:
            m = update["message"]
            if self._es_respuesta_de_cantera(m):
                return self._de_cantera(m)
            if m.get("text"):
                self._mensaje(m)

    def cargar_menu(self):
        """Carga el menú de comandos en Telegram solo si cambió (hash en el estado). Un error no corta nada."""
        menus = [({"type": "default"}, MENU_TODOS), ({"type": "chat", "chat_id": self.admin}, MENU_ADMIN)]
        for uid in sorted(self.estado.d["permisos"], key=int):  # cada ayudante ve solo lo que puede usar
            suyos = [x for x in MENU_ADMIN if self.puede(int(uid), "/" + x[0])]
            menus.append(({"type": "chat", "chat_id": int(uid)}, MENU_TODOS + [x for x in suyos if x not in MENU_TODOS]))
        firma = hashlib.sha256(json.dumps(menus, ensure_ascii=False).encode()).hexdigest()[:16]
        if self.estado.d.get("menu_hash") == firma:
            return False
        try:
            for scope, lista in menus:
                self.tg.comandos(scope, lista)
        except Exception as e:  # noqa: BLE001 - sin menú el bot igual funciona
            print(f"No pude cargar el menú de comandos: {type(e).__name__}: {e}", file=sys.stderr)
            return False
        self.estado.d["menu_hash"] = firma
        self.estado.guardar()
        return True

    # ---------- permisos: Marcelo y sus ayudantes ----------

    def puede(self, uid, que):
        """¿Puede usar ese comando (ej. "/batea") o ese permiso (ej. "alta")? Marcelo puede todo; un
        ayudante, lo que Marcelo le dio con /permiso. /permiso y /permisos son solo de Marcelo."""
        if uid == self.admin:
            return True
        suyos = (self.estado.d["permisos"].get(str(uid)) or {}).get("permisos") or []
        if "todo" in suyos and que not in ("/permiso", "/permisos"):
            return True
        return PERMISO_DE.get(que, que) in suyos

    def _con_permiso(self, que):
        """Marcelo y los ayudantes que tienen ese permiso (ej. a quiénes les llegan las altas)."""
        return [self.admin] + [int(u) for u in self.estado.d["permisos"] if self.puede(int(u), que)]

    def _nombre_ayudante(self, uid):
        return "Marcelo" if uid == self.admin else (self.estado.d["permisos"].get(str(uid)) or {}).get("nombre") \
            or f"ID {uid}"

    def _permiso(self, chat, arg):
        """/permiso <quién> <todo | nada | permisos sueltos>. Quién: chofer dado de alta o ID de Telegram."""
        validos = ", ".join(PERMISOS)
        palabras = arg.split()
        pedidos = []
        while palabras and normalizar(palabras[-1]).strip("/") in set(PERMISOS) | {"todo", "nada", "choferes",
                                                                                     "tractores", "bateas"}:
            pedidos.insert(0, normalizar(palabras.pop()).strip("/"))
        pedidos = ["chofer" if x == "choferes" else "tractor" if x == "tractores" else "batea" if x == "bateas"
                   else x for x in pedidos]
        quien = " ".join(palabras)
        if not quien or not pedidos:
            return self.tg.enviar(chat, AYUDA_PERMISO.format(validos))
        uid, nombre = self._buscar_cuenta(quien)
        if not uid:
            return self.tg.enviar(chat, f"No encuentro a «{quien}». Si es chofer, primero tiene que estar dado de "
                                  "alta (/alta y su DNI). Si no, que me mande /id y usá ese número: "
                                  f"/permiso 123456789 {' '.join(pedidos)}")
        if uid == self.admin:
            return self.tg.enviar(chat, "Vos ya podés todo.")
        if "nada" in pedidos:
            self.estado.d["permisos"].pop(str(uid), None)
            self.estado.guardar()
            self.cargar_menu()
            return self.tg.enviar(chat, f"✅ {nombre} ya no tiene permisos de ayudante.")
        nuevos = ["todo"] if "todo" in pedidos else sorted(set(pedidos), key=list(PERMISOS).index)
        self.estado.d["permisos"][str(uid)] = {"nombre": nombre, "permisos": nuevos}
        self.estado.guardar()
        self.cargar_menu()
        que = "todos los comandos (menos dar permisos)" if nuevos == ["todo"] else ", ".join(nuevos)
        try:
            self.tg.enviar(uid, f"✅ Marcelo te dio permiso para: {que}. Tus comandos están en el botón «Menú».")
        except Exception as e:  # noqa: BLE001 - si nunca le escribió al bot, Telegram no deja mandarle
            print(f"No pude avisarle a {nombre} de su permiso: {type(e).__name__}: {e}", file=sys.stderr)
        return self.tg.enviar(chat, f"✅ {nombre} puede usar: {que}.\nLa lista: /permisos · Sacárselos: "
                              f"/permiso {quien} nada")

    def _buscar_cuenta(self, quien):
        """(uid, nombre) de un chofer dado de alta (por nombre o DNI) o de un ID de Telegram suelto."""
        solo_num = re.sub(r"[\s.]", "", quien)
        cuentas = {}  # dni -> uid de los choferes con Telegram
        for u, d in self.estado.d["choferes"].items():
            cuentas.setdefault(d, int(u))
        dni = solo_num if solo_num.isdigit() and solo_num in cuentas else chofer_mencionado(quien, self.flota)[0]
        if dni and dni in cuentas:
            return cuentas[dni], chofer_por_dni(self.flota, dni)["nombre"].title()
        if solo_num.isdigit() and len(solo_num) >= 5 and not chofer_por_dni(self.flota, solo_num):
            ya = self.estado.d["permisos"].get(solo_num) or {}
            return int(solo_num), ya.get("nombre") or f"ID {solo_num}"
        return None, None

    def _lista_permisos(self, chat):
        ayudantes = self.estado.d["permisos"]
        if not ayudantes:
            return self.tg.enviar(chat, "No hay ayudantes. Para sumar uno: /permiso Torres chofer tractor alta "
                                  "(o todo)")
        lineas = ["Ayudantes:"] + [f"• {v['nombre']} (ID {u}): "
                                   + ("todo" if v["permisos"] == ["todo"] else ", ".join(v["permisos"]))
                                   for u, v in sorted(ayudantes.items(), key=lambda x: x[1]["nombre"])]
        return self.tg.enviar(chat, "\n".join(lineas))

    def revisar_colgados(self):
        """Pedidos que quedaron 'emitiendo' (la corrida se cortó en el POST) o vencidos."""
        for p in self.estado.d["pedidos"].values():
            if p["estado"] == "emitiendo":
                p["estado"] = "revisar"
                self.tg.enviar(self.admin, f"⚠️ El pedido de {p['nombre']} ({p['texto']!r}) se cortó "
                               "mientras se guardaba. Fijate en el sistema si la guía se creó; no lo reintento.")
                self._avisar_al_chofer(p, "Tu guía quedó a medias: se cortó mientras se guardaba. "
                                       "Ya le avisé a Marcelo para que se fije si se creó; no la pidas de nuevo "
                                       "todavía.")
            elif p["estado"] in ESPERANDO + ("cantera",) and p["creado"][:10] < hoy_art():
                p["estado"] = "vencido"
                self._avisar_al_chofer(p, "Tu pedido de guía quedó sin terminar de ayer, así que lo cerré. "
                                       "Si todavía la necesitás, pedila de nuevo.")
        self.estado.guardar()

    def _avisar_al_chofer(self, p, texto):
        """El que pidió la guía nunca queda esperando sin saber. Si el aviso no sale, no frena nada
        (al admin ya se le dijo) y queda en el log."""
        if not p.get("chat") or p["chat"] == self.admin:
            return False  # ya se lo dijimos como admin: no se le manda dos veces
        try:
            self.tg.enviar(p["chat"], texto, p.get("msg"))
            return True
        except Exception as e:  # noqa: BLE001 - avisar es extra, no puede cortar la corrida
            print(f"No pude avisarle al chofer del pedido {p.get('clave')}: {type(e).__name__}: {e}", file=sys.stderr)
            return False

    # ---------- resumen del día y control del despertador ----------

    def resumen_diario(self, desde_hora=19):
        """Una vez por día, a partir de las 19, le cuenta a Marcelo cómo fue la jornada: así no tiene
        que escribir /estado. Y cierra el día anterior: a veces terminan más tarde que la hora del
        resumen, y esas guías no entraban en ninguno. Si no pasó nada, no se manda."""
        ahora = datetime.now(G.ART)
        hoy, ayer = hoy_art(), (ahora - timedelta(days=1)).strftime("%Y-%m-%d")
        if ahora.hour < desde_hora or self.estado.d.get("resumen_dia") == hoy:
            return False
        partes = [self._resumen_de(hoy, f"📋 Resumen del {ahora.strftime('%d/%m')}")]
        if self._quedo_pendiente_de(ayer, desde_hora):
            partes.append(self._resumen_de(
                ayer, f"🌙 Cierre del {(ahora - timedelta(days=1)).strftime('%d/%m')} "
                      f"(lo que entró después de las {desde_hora})"))
        partes.append(self._sin_alta())
        partes = [x for x in partes if x]
        if not partes:
            return False  # un domingo tranquilo no merece un mensaje
        self.estado.d["resumen_dia"] = hoy  # se marca antes de mandar: si falla, no se repite cada corrida
        self.estado.guardar()
        if self.estado.d["pausa"]:
            partes.append(["⏸ La emisión automática está en pausa."])
        self.tg.enviar(self.admin, "\n\n".join("\n".join(x) for x in partes))
        return True

    def _pedidos_del(self, fecha):
        return [x for x in self.estado.d["pedidos"].values() if x["creado"][:10] == fecha]

    def _quedo_pendiente_de(self, fecha, desde_hora):
        """¿Vale la pena volver a contar ese día? Sí si entró algo después de la hora del resumen (no
        lo vio nadie) o si todavía hay algo sin cerrar."""
        return any(int(x["creado"][11:13]) >= desde_hora or x["estado"] in ESPERANDO + ("cantera", "revisar", "reintentar")
                   for x in self._pedidos_del(fecha))

    def _resumen_interactivo(self, uid, chat, arg):
        """Responde /resumen con el resumen del día pedido y botones para PDFs y links."""
        fecha = self._parsear_fecha_resumen(arg.strip())
        if fecha is None:
            return self.tg.enviar(chat, "No entendí la fecha. Usá: /resumen, /resumen ayer o /resumen 25/11")
        try:
            titulo = f"📋 Resumen {datetime.strptime(fecha, '%Y-%m-%d').strftime('%d/%m/%Y')}"
        except ValueError:
            titulo = f"📋 Resumen {fecha}"
        lineas = self._resumen_de(fecha, titulo)
        if not lineas:
            label = "Hoy" if fecha == hoy_art() else fecha
            return self.tg.enviar(chat, f"{label} no hubo actividad registrada.")
        botones = [[("📥 PDFs del día", f"pdfs_dia:{fecha}"), ("🔗 Links", f"links_dia:{fecha}")]]
        return self.tg.enviar(chat, "\n".join(lineas), botones=botones)

    @staticmethod
    def _parsear_fecha_resumen(arg):
        """Convierte el argumento de /resumen en una fecha YYYY-MM-DD. None si no se entiende."""
        if not arg:
            return hoy_art()
        ahora = datetime.now(G.ART)
        if normalizar(arg) in ("ayer", "anterior"):
            return (ahora - timedelta(days=1)).strftime("%Y-%m-%d")
        for fmt in ("%d/%m", "%d/%m/%Y", "%d-%m", "%d-%m-%Y"):
            try:
                d = datetime.strptime(arg, fmt)
                year = ahora.year if "%Y" not in fmt else d.year
                return d.replace(year=year).strftime("%Y-%m-%d")
            except ValueError:
                continue
        return None

    def _resumen_de(self, fecha, titulo):
        """Las líneas del resumen de un día, o una lista vacía si ese día no pasó nada."""
        del_dia = self._pedidos_del(fecha)
        if not del_dia:
            return []
        por_estado = {}
        for x in del_dia:
            por_estado.setdefault(x["estado"], []).append(x)
        emitidas = sorted(por_estado.get("emitida", []), key=lambda x: x["creado"])
        trabadas = [x for e in ("a_mano", "revisar", "rechazada", "prueba") for x in por_estado.get(e, [])]
        pendientes = [x for e in ESPERANDO + ("cantera", "cantera_respondio", "reintentar") for x in por_estado.get(e, [])]
        lineas = [titulo, f"Guías emitidas: {len(emitidas)}"]
        if len(emitidas) > GUIAS_DIA_ESTADISTICA:
            lineas.append(f"📊 Estadística: superó las {GUIAS_DIA_ESTADISTICA} guías en el día")
        lineas += [f"• {x['nombre'].title()}: {self._lugar(x['destino'])} ({x['creado'][11:16]})" for x in emitidas]
        if trabadas:
            lineas.append(f"Quedaron sin salir: {len(trabadas)}")
            lineas += [f"• {x['nombre'].title()}: {x.get('motivo') or x['estado']}" for x in trabadas]
        if pendientes:
            lineas.append(f"Esperando respuesta: {len(pendientes)}")
            lineas += [f"• {x['nombre'].title()}: {x['texto']!r} ({x['estado']})" for x in pendientes]
        return lineas

    def medir_demora(self, updates, ahora=None, minutos=10):
        """El despertador de Cloudflare arranca el bot al minuto de llegar un mensaje. Si un mensaje
        esperó mucho más, el despertador falló (lo nota el cron de respaldo de GitHub, una vez por hora).
        Antes se medía el hueco entre dos corridas y daba falsa alarma: sin pedidos el bot no corre, y
        eso está bien (01/12: "Estuve 113 minutos sin correr" sin que nada fallara)."""
        ahora = ahora or datetime.now(G.ART)
        laboral = (lambda d: d.weekday() < 6 and 7 <= d.hour < 20)
        fechas = [datetime.fromtimestamp(u["message"]["date"], G.ART) for u in updates
                  if isinstance((u.get("message") or {}).get("date"), int)]
        fechas = [f for f in fechas if laboral(f) and f.date() == ahora.date()]
        if not fechas:
            return False
        espera = int((ahora - min(fechas)).total_seconds() // 60)
        if espera < minutos:
            return False
        ultimo = self.estado.d.get("aviso_demora")
        if ultimo and ahora - datetime.fromisoformat(ultimo) < timedelta(hours=1):
            return False  # ya avisó hace poco: no llenar el chat
        self.estado.d["aviso_demora"] = ahora.isoformat(timespec="seconds")
        self.estado.guardar()
        self.tg.enviar(self.admin, f"⚠️ Un mensaje esperó {espera} minutos hasta que arranqué (lo normal es 1 o "
                       "2). El despertador de Cloudflare puede estar caído: mirá el Worker. Mientras tanto "
                       "corro una vez por hora por el respaldo de GitHub.")
        return True

    # ---------- página de Minería caída: el pedido espera y se reintenta solo ----------

    REINTENTO_HORAS = 3

    def hay_reintentos(self):
        return any(x["estado"] == "reintentar" for x in self.estado.d["pedidos"].values())

    def _esperar_mineria(self, p, e, aprobado):
        """La página de Minería no responde: no es culpa del pedido ni del bot, y se arregla sola cuando
        ellos la levantan. El pedido queda en espera y cada corrida lo reintenta (el despertador vuelve a
        arrancar el bot cada pocos minutos mientras haya alguno). Se avisa UNA vez a cada uno."""
        ahora = datetime.now(G.ART).isoformat(timespec="seconds")
        primera = p["estado"] != "reintentar"
        p["estado"], p["aprobado"], p["motivo"] = "reintentar", bool(aprobado or p.get("aprobado")), str(e)[:300]
        p["reintentos"] = p.get("reintentos", 0) + 1
        p.setdefault("reintentar_desde", ahora)
        self.estado.d.setdefault("mineria_caida", {"desde": ahora})["error"] = str(e)[:300]
        self.estado.guardar()
        if not primera:
            return
        self.tg.enviar(self.admin, f"🔴 La página de Minería (transporteminero.mendoza.gov.ar) está caída: {e}\n"
                       f"El pedido de {p['nombre']} queda en espera: lo reintento solo cada pocos minutos, hasta "
                       f"{self.REINTENTO_HORAS} horas, y le aviso al chofer cuando salga. No tenés que hacer nada.",
                       botones=[[("🔁 Probar ahora", f"emitir:{p['clave']}"), ("❌ Cancelar", f"cancelar:{p['clave']}")]])
        self._avisar_al_chofer(p, "⏳ La página de Minería (la del gobierno, donde se cargan las guías) no anda "
                               "en este momento. No es por tu pedido. La vuelvo a intentar sola cada pocos minutos "
                               "y te mando la guía apenas salga. No hace falta que la pidas de nuevo.")

    def _mineria_volvio(self):
        caida = self.estado.d.pop("mineria_caida", None)
        if not caida:
            return
        self.estado.guardar()
        try:
            minutos = int((datetime.now(G.ART) - datetime.fromisoformat(caida["desde"])).total_seconds() // 60)
        except (KeyError, ValueError):
            minutos = None
        self.tg.enviar(self.admin, "🟢 La página de Minería volvió" + (f" (estuvo caída {minutos} min)" if minutos is not None else "")
                       + ". Sigo con los pedidos que estaban en espera.")

    def reintentar_pendientes(self):
        """Cada corrida vuelve a probar los pedidos que esperan a la página de Minería. Si sigue caída,
        para en el primero (probar los demás solo gasta tiempo). Pasadas REINTENTO_HORAS, o al otro día,
        se rinde y se lo dice a los dos."""
        ahora = datetime.now(G.ART)
        for p in sorted((x for x in self.estado.d["pedidos"].values() if x["estado"] == "reintentar"),
                        key=lambda x: x["creado"]):
            try:
                desde = datetime.fromisoformat(p.get("reintentar_desde") or p["creado"])
            except ValueError:
                desde = ahora
            if ahora - desde > timedelta(hours=self.REINTENTO_HORAS) or desde.date() != ahora.date():
                p["estado"] = "consultar_admin"
                self.estado.guardar()
                self.tg.enviar(self.admin, f"⏰ La página de Minería siguió caída {self.REINTENTO_HORAS} horas: dejé de "
                               f"reintentar el pedido de {p['nombre']} ({p['texto']!r}). Probá cuando vuelva o hacela "
                               "a mano.", botones=[[("🔁 Reintentar", f"emitir:{p['clave']}"),
                                                    ("❌ Cancelar", f"cancelar:{p['clave']}")]])
                self._avisar_al_chofer(p, "La página de Minería sigue caída desde hace horas. Dejé de intentar "
                                       "solo; ya le avisé a Marcelo para que la cargue cuando vuelva.")
                continue
            chofer = chofer_por_dni(self.flota, p["dni"])
            if not chofer:
                p["estado"] = "consultar_admin"
                self.tg.enviar(self.admin, f"No encuentro al chofer del pedido en espera de {p['nombre']}: va a mano.")
                continue
            self._emitir(p, chofer, aprobado=p.get("aprobado", False))
            if p["estado"] == "reintentar":
                break  # sigue caída: los demás esperan a la próxima corrida
        self.estado.guardar()

    # ---------- mensajes ----------

    def _mensaje(self, m):
        uid, chat, texto = m["from"]["id"], m["chat"]["id"], m["text"].strip()
        privado = m["chat"].get("type") == "private"
        if not privado and chat not in self.estado.d["grupos"]:
            if texto.split("@")[0].lower() == "/grupo" and uid == self.admin:
                self.estado.d["grupos"].append(chat)
                return self.tg.enviar(chat, "✅ Listo, desde ahora tomo los pedidos de guía de este grupo.")
            return  # grupo no autorizado por Marcelo: no se lee
        if texto.startswith("/"):
            return self._comando(uid, chat, texto, m, privado)
        if (self.puede(uid, "batea") or self.puede(uid, "tractor")) and self.estado.d["flota_pend"].get(str(chat)):
            n = re.fullmatch(r"([1-4])(\s*ejes?)?", texto.strip(), re.I)
            if n:
                return self._ejes_pendientes(chat, int(n.group(1)))

        if uid == self.admin and privado:
            self._chofer_nuevo_en_pedido(chat, texto)
        dni = self.estado.d["choferes"].get(str(uid))
        if not dni:
            if not privado:
                return  # en el grupo, alguien sin alta: no se le contesta a cada mensaje
            if uid == self.admin:
                return self.tg.enviar(chat, "Hola Marcelo. " + AYUDA_ADMIN)
            return self.tg.enviar(chat, "Todavía no estás dado de alta. Mandá /alta y tu DNI, ej: /alta 12345678")
        chofer = chofer_por_dni(self.flota, dni)

        abierto = self._pedido_abierto(uid)
        extra = interpretar(texto, self._flota_con_canteras()) or Pedido(chofer_dni=chofer_mencionado(texto, self.flota)[0])
        if abierto and abierto["estado"] in EN_CHARLA and not extra.pide_guia:  # "guía ..." es un pedido nuevo
            if extra.tractor or extra.batea:
                abierto.pop("probable", None)  # lo dijo el chofer: ya no es una suposición
            if extra.tractor:
                abierto["tractor"], abierto["batea"] = extra.tractor, extra.batea or abierto.get("batea")
            elif extra.batea:
                abierto["batea"] = extra.batea
            if extra.destino:
                abierto["destino"] = extra.destino
            if extra.origen:
                abierto["origen"] = extra.origen
            if extra.chofer_dni:
                abierto["dni"] = extra.chofer_dni
                abierto["nombre"] = chofer_por_dni(self.flota, extra.chofer_dni)["nombre"]
            if extra.tractor or extra.batea or extra.destino or extra.origen or extra.chofer_dni:
                # Si la respuesta trae todo (chofer, conjunto y el destino ya está), es como un pedido completo
                abierto["confirmado"] = bool(extra.chofer_dni and extra.conjunto_explicito and abierto["destino"]
                                             and not extra.avisos)
                return self._avanzar(abierto)
            if abierto["estado"] == "esperando_chofer":
                return self.tg.enviar(chat, "No encuentro ese chofer en la lista. Escribí su nombre y apellido o su DNI.",
                                      m["message_id"])
            if abierto["estado"] == "esperando_destino":
                return self._iniciar_destino_libre(abierto, chat, texto, m["message_id"])
            if abierto["estado"] == "esperando_depto":
                return self._completar_destino_libre(abierto, chat, texto)

        pedido = interpretar(texto, self._flota_con_canteras())
        if not privado and (pedido is None or not (pedido.pide_guia or pedido.cantera)):
            return  # charla del grupo (km, gasoil, fotos): no es un pedido
        if pedido is None:
            return self.tg.enviar(chat, "No entendí el pedido. Ejemplo: guía a San Martín TR21 BA15", m["message_id"])
        if abierto:
            abierto["estado"] = "reemplazado"
        clave = f"{chat}:{m['message_id']}"
        # El chofer de la guía es el que nombra el pedido; si no nombra a nadie, el dueño de la cuenta.
        de_la_guia = chofer_por_dni(self.flota, pedido.chofer_dni) if pedido.chofer_dni else chofer
        p = {"clave": clave, "chat": chat, "msg": m["message_id"], "uid": uid, "dni_cuenta": dni,
             "saludo": (m["from"].get("first_name") or "").split(" ")[0],  # quien escribe, no el chofer vinculado
             "dni": de_la_guia["dni"], "nombre": de_la_guia["nombre"], "texto": texto,
             "creado": datetime.now(G.ART).isoformat(),
             "destino": pedido.destino, "origen": pedido.origen, "tractor": pedido.tractor,
             "batea": pedido.batea, "cantera": pedido.cantera, "avisos": pedido.avisos,
             # Pedido completo (chofer, conjunto y destino, sin nada raro): no se pregunta. El chofer cuenta
             # como dado si lo nombra, o si pide para sí mismo con un tractor que no es de otro chofer
             # (Marcelo no: su cuenta está vinculada a un chofer solo para probar). Con pocos datos, confirma.
             "confirmado": bool(pedido.conjunto_explicito and pedido.destino and not pedido.avisos
                                and (pedido.chofer_dni or (uid != self.admin and self._tractor_es_suyo(
                                    pedido.tractor, de_la_guia["dni"])))),
             "estado": "nuevo"}
        self.estado.d["pedidos"][clave] = p
        if pedido.destino_libre_texto and not pedido.destino:
            self._iniciar_destino_libre(p, chat, pedido.destino_libre_texto, m["message_id"])
        else:
            self._avanzar(p)

    def _comando(self, uid, chat, texto, m, privado):
        cmd, arg = (re.match(r"(\S+)\s*(.*)", texto, re.S).groups())
        cmd = cmd.split("@")[0].lower()
        if "/" in cmd[1:]:  # /Flota/Tractores, /Equipo/Choferes: lo de después de la barra es el primer dato
            partes = cmd[1:].split("/")
            cmd, arg = "/" + partes[0], " ".join(x for x in partes[1:] if x) + ("\n" + arg if arg else "")
        if cmd == "/equipo":
            cmd = "/flota"
        if cmd == "/flota":  # /flota tractores + una lista abajo = cargar esa lista
            que, _, resto = arg.strip().partition("\n")
            primera, _, cabeza = que.strip().partition(" ")  # /Equipo/Choferes TRANSPORTES PEREZ: la empresa
            plural = {"tractores": "/tractores", "bateas": "/bateas", "choferes": "/choferes"}.get(normalizar(primera))
            if plural and resto.strip():
                cmd, arg = plural, (cabeza.strip() + "\n" if cabeza.strip() else "") + resto
        if cmd == "/id":
            return self.tg.enviar(chat, f"Tu ID de Telegram es {uid}")
        if cmd == "/mejora":
            return self._mejora(uid, chat, arg, m)
        if cmd in ("/direcciones", "/mapa", "/mapas", "/editar"):
            if arg.strip() and privado and self.puede(uid, "direcciones"):
                return self._lugar_nuevo(uid, chat, arg)
            return self._direcciones(chat, m if privado else None)
        if not privado:
            if cmd in ("/alta", "/cantera", "/start"):
                return self.tg.enviar(chat, "Eso mandámelo por privado: tocá mi nombre y después «Enviar mensaje».",
                                      m["message_id"])
            return
        if cmd == "/start" and arg.strip() and arg.strip() != "alta":  # link personal de invitación
            return self._start_invitacion(uid, chat, arg.strip(), m)
        if cmd == "/start":
            return self.tg.enviar(chat, f"Hola! Soy el bot de guías de {self.empresa}.\n" + AYUDA_ALTA +
                                  "\nDespués, los choferes piden la guía así: guía a San Martín TR21 BA15\n"
                                  + AYUDA_MAPAS + "\n" + AYUDA_MEJORA)
        if cmd == "/cantera" and arg.strip() and self.puede(uid, "cantera"):
            return self._cantera_nueva(uid, chat, arg)
        if cmd in ("/alta", "/cantera"):
            return self._alta(uid, chat, arg, m)
        if cmd in ("/permiso", "/permisos") and uid == self.admin:
            # Con datos, /permiso y /permisos son lo mismo (Marcelo escribió "/permisos Muñoz alta")
            return self._permiso(chat, arg) if arg.strip() else (
                self._lista_permisos(chat) if cmd == "/permisos" else
                self.tg.enviar(chat, AYUDA_PERMISO.format(", ".join(PERMISOS))))
        if not self.puede(uid, cmd):
            if uid != self.admin and str(uid) in self.estado.d["permisos"] and cmd in PERMISO_DE:
                return self.tg.enviar(chat, "Ese comando no lo tenés habilitado: pedíselo a Marcelo.")
            if uid != self.admin:
                return self.tg.enviar(chat, "Comando no disponible.")
        if cmd in ("/choferes", "/tractores", "/bateas"):
            if not arg.strip():  # sola, la lista; con datos, como /chofer, /tractor o /batea
                return self.tg.enviar(chat, self._texto_flota(cmd[1:]))
            cmd = {"/choferes": "/chofer", "/tractores": "/tractor", "/bateas": "/batea"}[cmd]
        if cmd in ("/chofer", "/tractor", "/batea") and len([x for x in arg.splitlines() if x.strip()]) > 1:
            return self._carga_masiva(uid, chat, cmd, [x for x in arg.splitlines() if x.strip()])
        if cmd == "/qr":
            return self._qr(chat)
        if cmd == "/invitar":
            return self._invitar(chat, arg)
        if cmd in ("/flota", "/conjunto", "/batea", "/baja", "/tractor", "/chofer"):
            return self._propios(chat, cmd, arg, uid)
        if cmd == "/deshacer":
            return self._deshacer(chat)
        if cmd == "/parejas":
            return self._parejas(chat, arg)
        if cmd == "/pausa":
            self.estado.d["pausa"] = True
            return self.tg.enviar(chat, "⏸ Emisión automática en pausa: todo pedido te lo consulto.")
        if cmd == "/seguir":
            self.estado.d["pausa"] = False
            return self.tg.enviar(chat, "▶️ Emisión automática activa.")
        if cmd == "/resumen":
            return self._resumen_interactivo(uid, chat, arg)
        if cmd == "/estado":
            abiertos = [p for p in self.estado.d["pedidos"].values()
                        if p["estado"] in ESPERANDO + ("cantera", "reintentar")]
            canteras = ", ".join(f"{v['razon_social']} ({formatear_cuit(v['cuit'])})"
                                 for v in self.estado.d["canteras"].values()) or "ninguna"
            lineas = [f"Modo: {'ENSAYO (edita una guía diferida)' if self.ensayo else 'EMITE' if self.emitir else 'PRUEBA (no guarda guías)'}"
                      f"{' · EN PAUSA' if self.estado.d['pausa'] else ''}",
                      f"Emitidas hoy: {self.estado.emitidas_hoy()}",
                      f"Choferes dados de alta: {len(self.estado.d['choferes'])}",
                      f"Canteras en Telegram: {canteras}",
                      f"Grupos: {len(self.estado.d['grupos'])}",
                      f"Pedidos pendientes: {len(abiertos)}"]
            lineas += [f"• {p['nombre']}: {p['texto']!r} ({p['estado']})" for p in abiertos]
            return self.tg.enviar(chat, "\n".join(lineas))
        if cmd == "/pdf":
            if not arg.strip() and uid != self.admin:  # «los que te faltan» se lleva solo para Marcelo
                return self.tg.enviar(chat, "Decime el ID o el link de la guía, ej: /pdf 6aec62107f667a4237089b9f")
            if not arg.strip():
                return self._pdf_pendientes(chat)
            gid = arg.strip().rstrip("/").rsplit("/", 1)[-1]
            corto = gid.lstrip("….").lower()  # los últimos 6 como los muestra /auditoria ("…7371aa")
            if re.fullmatch(r"[0-9a-f]{6,23}", corto):
                tiene = sorted({p["guia_id"] for p in self.estado.d["pedidos"].values()
                                if p.get("guia_id") and p["guia_id"].endswith(corto)})
                if len(tiene) != 1:
                    return self.tg.enviar(chat, f"Hay más de una guía que termina en {corto}: pasame el ID completo."
                                          if tiene else f"No encontré ninguna guía que termine en {corto} "
                                          "(el bot guarda los últimos 60 días). Con el ID o el link completo sí la busco.")
                gid = tiene[0]
            if not re.fullmatch(r"[0-9a-f]{24}", gid):
                return self.tg.enviar(chat, "Decime el ID o el link de la guía, ej: /pdf 6aec62107f667a4237089b9f "
                                      "(o /pdf solo: te mando los de hoy que te faltan)")
            return self.mandar_pdf(chat, gid, f"Guía {gid}")
        if cmd == "/prueba":
            return self._prueba_real(uid, chat, arg, m) if arg.strip() else self._prueba(chat)
        if cmd == "/auditoria":
            return self._auditoria(uid, chat, arg)
        return self.tg.enviar(chat, AYUDA_ADMIN)

    # ---------- auditoría: cuántas guías salieron y qué entrega falló ----------

    def _guias_mineria(self, desde):
        """El listado de la página de Minería que cubre desde esa fecha: (guías, cuántas se pidieron, error)."""
        dias = (datetime.now(G.ART).date() - datetime.strptime(desde, "%Y-%m-%d").date()).days + 1
        pedidas = min(1000, max(200, 40 * dias))
        try:
            self.sistema.login()
            return self.sistema.guias(n=pedidas), pedidas, None
        except ErrorSistema as e:
            return None, pedidas, e

    def _auditoria(self, uid, chat, arg):
        desde = AU.desde_de(arg, datetime.now(G.ART))
        if desde is None:
            return self.tg.enviar(chat, "No entendí el período. Usá: /auditoria (7 días), /auditoria 30, "
                                  "/auditoria hoy o /auditoria 27/11")
        guias, pedidas, error = self._guias_mineria(desde)
        r = AU.contar(self.estado.d["pedidos"], guias, desde, abiertos=ESPERANDO + ("cantera", "cantera_respondio", "reintentar"),
                      pedidas=pedidas)
        lineas = AU.texto(r, con_app=bool(self.aviso_app), error_mineria=error)
        pend = AU.pendientes_app(self.estado.d["pedidos"], desde) if self.aviso_app else []
        botones = ([[(f"📤 Reenviar {len(pend)} avisos a la app", f"reenviar_app:{desde}")]]
                   if pend and uid == self.admin else None)
        return self.tg.enviar(chat, "\n".join(lineas)[:4000], botones=botones)

    def _reenviar_app(self, chat, desde):
        """Reenvía a la app de equipos los avisos que fallaron o no tienen dato. La app ignora los que ya tiene
        (responde repetida), así que reenviar de más no duplica nada."""
        pend = AU.pendientes_app(self.estado.d["pedidos"], desde)
        if not self.aviso_app or not pend:
            return self.tg.enviar(chat, "No queda ningún aviso para reenviar a la app.")
        guias, _, error = self._guias_mineria(desde)
        por_id = {g.get("_id"): g for g in guias or []}
        cuenta, fallas, inicio, hechos = Counter(), [], time.monotonic(), 0
        for p in pend:
            if hechos and time.monotonic() - inicio > TIEMPO_REENVIO:
                break  # lo que no entra queda para el próximo toque (la corrida se corta a los 5 min)
            hechos += 1
            g = por_id.get(p["guia_id"])
            if g is None:
                try:
                    g = self.sistema.guia(p["guia_id"])
                except ErrorSistema as e:
                    fallas.append(f"…{p['guia_id'][-6:]}: no pude leerla en Minería ({e})"[:200])
                    cuenta["falló"] += 1
                    continue
            c = {"tractor": p.get("tractor"), "tractor_dominio": g.get("dominio"), "batea": p.get("batea"),
                 "batea_dominio": (g.get("camion") or {}).get("patenteAcoplado") or None, "ejes": g.get("cantidadEjes")}
            estado = self._avisar_a_la_app(p, g, c, p["guia_id"], self._origen_de(p))
            cuenta[estado] += 1
            if estado == "falló":
                fallas.append(f"…{p['guia_id'][-6:]}: {p['aviso_app']}"[:200])
        self.estado.guardar()
        lineas = [f"📤 Reenvío a la app de equipos: {cuenta['ok']} nuevos · {cuenta['repetida']} ya estaban · "
                  f"{cuenta['falló']} fallaron"]
        if error:
            lineas.append(f"(La página de Minería no respondió el listado: {str(error)[:150]})")
        lineas += [f"• {f}" for f in fallas[:15]]
        quedan = len(pend) - hechos
        if quedan:
            lineas.append(f"Quedan {quedan}: tocá de nuevo para seguir (van por tandas para no cortar el bot).")
        return self.tg.enviar(chat, "\n".join(lineas),
                              botones=[[(f"📤 Seguir: {quedan} más", f"reenviar_app:{desde}")]] if quedan else None)

    def _pdf_pendientes(self, chat):
        """/pdf solo: reenvía a Marcelo los PDF que no le llegaron (sin copiar IDs): los de hoy que no tienen la marca
        y los de cualquier día cuyo envío quedó anotado como fallido (pdf_admin False). Los de antes de anotar
        entregas (sin dato) no se mandan: no se sabe si le llegaron."""
        faltan = [p for p in sorted(self.estado.d["pedidos"].values(), key=lambda p: p["creado"])
                  if p["estado"] == "emitida" and p.get("guia_id")
                  and ((p["creado"][:10] == hoy_art() and not p.get("pdf_admin")) or p.get("pdf_admin") is False)]
        if not faltan:
            return self.tg.enviar(chat, "No te falta ningún PDF. Para una en particular: /pdf <ID, link o los últimos 6 del ID>")
        self.tg.enviar(chat, f"Te mando {len(faltan)} PDF que te faltaban.")
        for p in faltan:
            if self.mandar_pdf(chat, p["guia_id"], f"Guía {p['guia_id']} – {p['nombre']} ({p['creado'][11:16]})"):
                p["pdf_admin"] = True
        self.estado.guardar()

    # ---------- propios: mantener la flota al día desde Telegram ----------

    def _propios(self, chat, cmd, arg, uid=None):
        """Batea nueva, batea vendida, cambio de conjunto o tractor nuevo. Se guarda como cambio sobre la
        flota base (el secreto FLOTA_JSON no se toca). No cambia Mis Camiones del sistema."""
        f = self.flota
        if cmd == "/flota":
            return self.tg.enviar(chat, self._texto_flota(arg))
        t = arg.upper()
        tr = re.search(r"\b(TR|VL)\s*(\d{1,2})\b", t)
        tr = f"{tr.group(1)}{int(tr.group(2)):02d}" if tr else None
        ba = re.search(r"\bBA\s*(\d{1,2})\b", t)
        ba = f"BA{int(ba.group(1)):02d}" if ba else None
        sin_internos = re.sub(r"\b(TR|VL|BA)\s*\d+", " ", t)
        patente = next((w for w in re.findall(r"[A-Z0-9]+", sin_internos) if RE_PATENTE.match(w)), None)
        if cmd == "/conjunto":
            if tr not in f["tractores"]:
                return self.tg.enviar(chat, "Decime el tractor y su chofer, ej: /conjunto TR18 Torres")
            dni, _ = chofer_mencionado(sin_internos, f)
            if not dni:
                return self.tg.enviar(chat, f"Decime el chofer del {tr}, ej: /conjunto {tr} Torres. Las bateas ya no "
                                      "quedan fijas con un tractor: el chofer la dice en cada pedido.")
            cambio = {"op": "conjunto", "tr": tr, "dni": dni}
        elif cmd == "/batea":
            if not ba or not patente:
                return self.tg.enviar(chat, "Decime el interno y la patente, ej: /batea BA23 AB123CD. "
                                      "Después te pregunto los ejes (o ponelos ya: /batea BA23 AB123CD 2 ejes)")
            cambio = {"op": "batea", "ba": ba, "dominio": patente}
            ejes = re.search(r"\b([1-4])\s*EJES?\b", t)
            if not ejes:  # no se asume: una batea de 2 ejes cargada como de 3 da mal el peso de toda la guia
                return self._preguntar_ejes(chat, cambio, f"¿Cuántos ejes tiene la batea {ba}?", (2, 3, 4))
            cambio["ejes"] = int(ejes.group(1))
        elif cmd == "/baja":
            if patente and not ba:
                ba = next((k for k, v in f["bateas"].items() if v == patente), None)
            if ba not in f["bateas"]:
                return self.tg.enviar(chat, "Decime la batea vendida, ej: /baja BA14 o /baja AB108XC")
            cambio = {"op": "baja", "ba": ba}
        elif cmd == "/chofer":
            dni = re.search(r"\b\d{1,2}\.?\d{3}\.?\d{3}\b", arg)
            nombre = " ".join(re.sub(r"[\d.]+", " ", arg).split()).upper()
            if not dni or len(nombre.split()) < 2:
                return self.tg.enviar(chat, "Decime DNI y nombre y apellido, ej: /chofer 30123456 JUAN PEREZ")
            cambio = {"op": "chofer", "dni": re.sub(r"\D", "", dni.group(0)), "nombre": nombre}
        else:  # /tractor TR40 AB123CD 6 [BA23] [chofer por nombre, apellido o DNI]
            sin_patentes = re.sub(r"[A-Z]{2}\d{3}[A-Z]{2}|[A-Z]{3}\d{3}", " ", sin_internos)
            ejes = re.search(r"\b([2-9])\b", sin_patentes)
            if not tr or not patente:
                return self.tg.enviar(chat, "Decime el interno y la patente, ej: /tractor TR40 AB123CD 3 "
                                      "(y si querés, el chofer: /tractor TR40 AB123CD 3 Torres)")
            cambio = {"op": "tractor", "tr": tr, "dominio": patente}
            if ejes:
                cambio["ejes"] = int(ejes.group(1))
            if ba:
                if ba not in f["bateas"]:
                    return self.tg.enviar(chat, f"No conozco la batea {ba}. Cargala antes con /batea {ba} AB123CD")
                cambio["ba"] = ba  # solo para calcular los ejes del tractor si dio el total; no queda fija
            dni, ambiguo = chofer_mencionado(sin_patentes, f)
            resto = [w for w in re.findall(r"[A-ZÁÉÍÓÚÑ]+|\d{7,8}", re.sub(r"\b[2-9]\b", " ", sin_patentes))
                     if w not in PALABRAS_DE_ALTA]
            if ambiguo:
                return self.tg.enviar(chat, f"«{' '.join(resto)}» coincide con más de un chofer: poné nombre y apellido o el DNI.")
            if resto and not dni:
                return self.tg.enviar(chat, f"No encuentro al chofer «{' '.join(resto)}» en la lista. "
                                      "Agregalo antes con /chofer DNI NOMBRE APELLIDO")
            if dni:
                cambio["dni"] = dni
            if "ejes" not in cambio:
                return self._preguntar_ejes(chat, cambio, f"¿Cuántos ejes tiene el tractor {tr}, sin la batea?", (2, 3))
        nuevo = cmd == "/tractor" and tr not in f["tractores"]
        return self._guardar_cambio(chat, cmd, cambio, nuevo, uid)

    def _guardar_cambio(self, chat, cmd, cambio, nuevo, uid=None):
        cambio["cuando"] = datetime.now(G.ART).isoformat(timespec="minutes")
        uid = chat if uid is None else uid
        if uid != self.admin:
            cambio["por"] = uid  # lo cargó un ayudante
        self.estado.d["flota_cambios"].append(cambio)
        self.flota = aplicar_cambios(self.flota_base, self.estado.d["flota_cambios"])
        confirmacion = self._confirmacion(cmd, cambio, nuevo)
        botones = None
        if cmd == "/chofer":
            confirmacion += self._alta_por_chofer(cambio["dni"])
            botones = self._botones_invitacion([cambio["dni"]], cambio["cuando"])
            if botones:
                confirmacion += ("\nMandale su link con el botón o mostrale el QR que te mando abajo: lo toca o lo "
                                 "escanea, aprieta «Iniciar» y queda adentro.")
        self.estado.guardar()
        if uid != self.admin:  # Marcelo se entera de lo que cargan sus ayudantes
            self.tg.enviar(self.admin, f"👷 {self._nombre_ayudante(uid)} cargó: {confirmacion}\n"
                           "Si está mal: /deshacer")
        enviado = self.tg.enviar(chat, confirmacion, botones=botones)
        if botones:
            self._mandar_qrs(chat, [cambio["dni"]])
        return enviado

    def _alta_por_chofer(self, dni):
        """/chofer también da el alta. Si el chofer ya mandó /alta (con un DNI que no estaba, o esperando
        aprobación), queda adentro ya y se le avisa. Si no, su primer /alta con ese DNI entra sin aprobar."""
        chofer = chofer_por_dni(self.flota, dni)
        nombre = chofer["nombre"].title()
        cuenta = self.estado.d["altas_sin_lista"].pop(dni, None)
        esperando = next((u for u, a in self.estado.d["altas"].items() if a["dni"] == dni), None)
        if esperando:
            cuenta = dict(self.estado.d["altas"].pop(esperando), uid=int(esperando))
        ya = [u for u, d in self.estado.d["choferes"].items() if d == dni]
        if cuenta:
            self.estado.d["choferes"][str(cuenta["uid"])] = dni
            self.estado.d["altas_listas"].pop(dni, None)
            try:
                self.tg.enviar(cuenta["chat"], self._bienvenida(dni))
            except Exception as e:  # noqa: BLE001 - el alta ya quedó; el aviso es extra
                print(f"No pude avisarle el alta a {nombre}: {type(e).__name__}: {e}", file=sys.stderr)
            return " y dado de alta: ya le avisé que puede pedir guías."
        if ya:
            return ". Ya estaba dado de alta en Telegram."
        self.estado.d["altas_listas"][dni] = datetime.now(G.ART).isoformat(timespec="minutes")
        return " y con el alta aprobada."

    # ---------- carga rápida: listas, chofer nuevo en un pedido, direcciones y canteras ----------

    def _carga_masiva(self, uid, chat, cmd, lineas):
        """/Equipo/Choferes, /Flota/Tractores o /Flota/Bateas con una línea por cada uno. Carga las que
        se entienden, dice cuáles no, y los choferes quedan con el alta aprobada."""
        lote = datetime.now(G.ART).isoformat(timespec="seconds")
        cargados, mal, nuevos = [], [], []
        empresa = None
        if cmd == "/chofer" and not re.search(r"\d", lineas[0]):  # 1ª línea sin DNI = la empresa de todos
            empresa = " ".join(lineas.pop(0).upper().split())
        for linea in lineas:
            cambio, error = self._leer_linea(cmd, linea)
            if error:
                mal.append(f"• {linea.strip()} → {error}")
                continue
            cambio.update(cuando=lote[:16], lote=lote)
            if empresa and cmd == "/chofer":
                cambio["empresa"] = empresa
            if uid != self.admin:
                cambio["por"] = uid
            self.estado.d["flota_cambios"].append(cambio)
            self.flota = aplicar_cambios(self.flota_base, self.estado.d["flota_cambios"])
            if cmd == "/chofer":
                entro = self._alta_por_chofer(cambio["dni"]).startswith(" y dado")
                cargados.append(f"• {cambio['dni']} {cambio['nombre']}{' (ya tenía Telegram: le avisé)' if entro else ''}")
                if not entro:
                    nuevos.append(cambio["dni"])
            elif cmd == "/tractor":
                cargados.append(f"• {self._linea_tractor(cambio['tr'])}")
            else:
                cargados.append(f"• {cambio['ba']} {cambio['dominio']} · {cambio['ejes']} ejes")
        self.estado.guardar()
        que = {"/chofer": "choferes", "/tractor": "tractores", "/batea": "bateas"}[cmd]
        de = f" de {empresa.title()}" if empresa else ""
        partes = [f"✅ {len(cargados)} {que}{de} cargados:" if cargados else f"No cargué ningún {que[:-2]}."] + cargados
        if mal:
            partes += ["", f"⚠️ No entendí {len(mal)} línea{'s' if len(mal) > 1 else ''} (no las cargué):"] + mal
        if cmd == "/chofer" and cargados:
            partes += ["", "Todos con el alta aprobada: ya están en condiciones de pedir guías. Mandale a cada uno "
                           "su link con los botones de abajo o mostrale su QR (te los mando abajo): lo toca o lo "
                           "escanea, aprieta «Iniciar» y queda adentro. Si algo quedó mal: /deshacer borra la lista entera."]
        elif cargados:
            partes += ["", "Si algo quedó mal: /deshacer borra la lista entera. Todo: /flota " + que]
        texto = "\n".join(partes)
        if uid != self.admin:
            self.tg.enviar(self.admin, f"👷 {self._nombre_ayudante(uid)} cargó una lista:\n{texto}")
        botones = self._botones_invitacion(nuevos, lote) if cmd == "/chofer" else None
        enviado = self.tg.enviar(chat, texto, botones=botones)
        if botones:
            self._mandar_qrs(chat, nuevos)
        return enviado

    def _mandar_qrs(self, chat, dnis):
        """El QR del link personal de cada chofer recién cargado, para mostrárselo o imprimirlo. Si la
        imagen no sale, el link (que ya está en el botón) sirve igual."""
        for dni in dnis:
            link, chofer = self._link_bot(self._invitacion(dni)), chofer_por_dni(self.flota, dni)
            if not link or not chofer:
                continue
            titulo = (f"QR de {chofer['nombre'].title()}: que lo escanee con el celular, toque «Iniciar» y queda "
                      f"adentro. Sirve una sola vez (si se pierde: /invitar {dni}).\n{link}")
            try:
                self.tg.enviar_foto(chat, QR_SERVICIO + urllib.parse.quote(link, safe=""), titulo)
            except Exception as e:  # noqa: BLE001 - el link ya salió en el botón
                print(f"No salió el QR de {dni}: {type(e).__name__}: {e}", file=sys.stderr)

    # ---------- invitaciones: link personal, QR, aviso en el grupo y recordatorio ----------

    def _bienvenida(self, dni):
        """Lo que recibe el chofer cuando queda dado de alta."""
        chofer = chofer_por_dni(self.flota, dni) or {"nombre": "", "dni": dni}
        nombre = chofer["nombre"].title().split(" ")[0] if chofer["nombre"] else ""
        otra = chofer.get("empresa") and normalizar(chofer["empresa"]) != normalizar(self.empresa)
        de = f" como chofer de {chofer['empresa'].title()}" if otra else ""
        return (f"✅ Hola {nombre}, ya podés pedirnos guías a {self.empresa}{de}.\n"
                "Pedila escribiendo acá, ej: guía a San Martín TR21 BA15\n" + AYUDA_MAPAS)

    def _usuario_bot(self):
        """El @usuario del bot (se pide una vez a Telegram y queda en el estado)."""
        if not self.estado.d.get("bot_usuario"):
            try:
                self.estado.d["bot_usuario"] = (self.tg.yo() or {}).get("username")
            except Exception as e:  # noqa: BLE001 - sin usuario no hay links, pero /alta sigue andando
                print(f"No pude leer el usuario del bot: {type(e).__name__}: {e}", file=sys.stderr)
        return self.estado.d.get("bot_usuario")

    def _link_bot(self, dato="alta"):
        usuario = self._usuario_bot()
        return f"https://t.me/{usuario}?start={dato}" if usuario else None

    def _invitacion(self, dni, renovar=False):
        """El código del link personal de un chofer. No vence, pero sirve una sola vez; /invitar lo renueva
        (y el anterior deja de andar). Es al azar: con el DNI cualquiera se haría pasar por el chofer."""
        invitaciones = self.estado.d.setdefault("invitaciones", {})
        viejo = next((k for k, v in invitaciones.items() if v["dni"] == dni), None)
        if viejo and not renovar:
            return viejo
        invitaciones.pop(viejo, None)
        codigo = secrets.token_urlsafe(12)
        invitaciones[codigo] = {"dni": dni, "creado": datetime.now(G.ART).isoformat(timespec="minutes")}
        return codigo

    def _botones_invitacion(self, dnis, lote=None):
        """Un botón por chofer que abre Telegram para mandarle su link (con el mensaje ya escrito), y
        «Avisar en el grupo» si hay grupos."""
        filas = []
        for dni in dnis:
            link = self._link_bot(self._invitacion(dni))
            chofer = chofer_por_dni(self.flota, dni)
            if not link or not chofer:
                continue
            texto = (f"Hola {chofer['nombre'].title().split(' ')[0]}! Ya podés pedirnos guías a {self.empresa} por "
                     "Telegram. Tocá este link y apretá «Iniciar»:")
            compartir = "https://t.me/share/url?" + urllib.parse.urlencode({"url": link, "text": texto})
            filas.append([(f"📨 Mandarle el link a {chofer['nombre'].title()}", compartir)])
        if filas and lote and self.estado.d["grupos"]:
            self.estado.d.setdefault("avisos_grupo", {})[lote[:19]] = list(dnis)
            filas.append([("📢 Avisar en el grupo", f"grupo:{lote[:19]}")])
        return filas or None

    def _start_invitacion(self, uid, chat, codigo, m):
        """El chofer tocó su link: queda dado de alta sin escribir nada."""
        datos = self.estado.d.setdefault("invitaciones", {}).pop(codigo, None)
        chofer = chofer_por_dni(self.flota, datos["dni"]) if datos else None
        if not chofer:
            return self.tg.enviar(chat, "Ese link ya se usó o se renovó. Pedile uno nuevo a Marcelo, o mandá /alta "
                                  "y tu DNI, ej: /alta 12345678")
        self.estado.d["choferes"][str(uid)] = chofer["dni"]
        for lista in ("altas_listas", "altas_sin_lista"):
            self.estado.d[lista].pop(chofer["dni"], None)
        usuario = m["from"].get("username") or m["from"].get("first_name", "")
        self.estado.guardar()
        self.tg.enviar(self.admin, f"Alta por link: {chofer['nombre'].title()} entró con la cuenta de Telegram "
                       f"«{usuario}».")
        return self.tg.enviar(chat, self._bienvenida(chofer["dni"]))

    def _invitar(self, chat, arg):
        """/invitar <DNI o nombre>: link nuevo para un chofer (el anterior deja de andar)."""
        solo = re.sub(r"[\s.]", "", arg)
        dni = solo if chofer_por_dni(self.flota, solo) else chofer_mencionado(arg, self.flota)[0]
        if not dni:
            return self.tg.enviar(chat, "Decime el chofer: /invitar 14256389 o /invitar Honguito")
        chofer = chofer_por_dni(self.flota, dni)
        if dni in self.estado.d["choferes"].values():
            return self.tg.enviar(chat, f"{chofer['nombre'].title()} ya está dado de alta en Telegram.")
        self._invitacion(dni, renovar=True)
        botones = self._botones_invitacion([dni])
        self.estado.guardar()
        if not botones:
            return self.tg.enviar(chat, "No pude armar el link (no sé el usuario del bot). Que mande /alta y su DNI.")
        return self.tg.enviar(chat, f"🔗 Link nuevo para {chofer['nombre'].title()} (el anterior ya no anda). "
                              "Mandáselo con el botón.", botones=botones)

    def _qr(self, chat):
        """QR al bot para imprimir. No vence: es el link al bot, sin ningún dato personal."""
        link = self._link_bot("alta")
        if not link:
            return self.tg.enviar(chat, "No pude armar el QR: no sé el usuario del bot.")
        titulo = (f"Escaneá para pedir guías a {self.empresa} por Telegram. Se abre el bot: tocá «Iniciar» y mandá "
                  f"/alta y tu DNI. No vence.\n{link}")
        try:
            return self.tg.enviar_foto(chat, QR_SERVICIO + urllib.parse.quote(link, safe=""), titulo)
        except Exception as e:  # noqa: BLE001 - sin la imagen, el link sirve igual
            return self.tg.enviar(chat, f"No pude mandar la imagen del QR ({e}). El link: {link}")

    def _aviso_grupo(self, uid, lote):
        """Botón «Avisar en el grupo»: los saluda en los grupos del bot."""
        dnis = self.estado.d.get("avisos_grupo", {}).pop(lote, None)
        if not dnis:
            return self.tg.enviar(uid, "Ese aviso ya se mandó.")
        nombres = [chofer_por_dni(self.flota, d)["nombre"].title() for d in dnis if chofer_por_dni(self.flota, d)]
        usuario = self._usuario_bot()
        texto = (f"👋 Bienvenidos {', '.join(nombres)}: ya pueden pedirnos guías a {self.empresa}. Primero abran el bot"
                 + (f" (@{usuario})" if usuario else "") + ", toquen «Iniciar» y manden /alta y su DNI. Después "
                 "pidan la guía acá o por privado, ej: guía a San Martín TR21 BA15")
        for g in self.estado.d["grupos"]:
            self.tg.enviar(g, texto)
        self.estado.guardar()
        return self.tg.enviar(uid, f"📢 Avisé en {len(self.estado.d['grupos'])} grupo(s).")

    def _sin_alta(self, dias=2):
        """Choferes y canteras cargados hace más de `dias` que todavía no entraron al bot."""
        corte = (datetime.now(G.ART) - timedelta(days=dias)).isoformat()
        lineas = []
        for clave, cuando in self.estado.d["altas_listas"].items():
            if cuando >= corte:
                continue
            if clave.startswith("cuit:"):
                c = next((v for v in self._canteras().values() if v.get("cuit") == clave[5:]), None)
                lineas.append(f"• {c['razon_social'] if c else formatear_cuit(clave[5:])} (cantera)")
            elif chofer_por_dni(self.flota, clave):
                lineas.append(f"• {chofer_por_dni(self.flota, clave)['nombre'].title()} → /invitar {clave}")
        return (["⏳ Cargados hace más de 2 días que todavía no entraron al bot (llamalos o mandales el link):"]
                + lineas) if lineas else []

    def _leer_linea(self, cmd, linea):
        """(cambio, error) de una línea de lista: «14256389 PEPE HONGUITO», «TR32 AF878MF 3» o
        «BA20 AE933RF 3». Los ejes no se adivinan: de ellos sale el peso de la guía."""
        t = linea.upper()
        if cmd == "/chofer":
            dni = re.search(r"\b\d{1,2}\.?\d{3}\.?\d{3}\b", t)
            nombre = " ".join(re.sub(r"[^A-ZÁÉÍÓÚÜÑ ]+", " ", t).split())
            if not dni or len(nombre.split()) < 2:
                return None, "falta el DNI o el nombre y apellido (ej: 14256389 PEPE HONGUITO)"
            return {"op": "chofer", "dni": re.sub(r"\D", "", dni.group(0)), "nombre": nombre}, None
        interno = re.search(r"\b(TR|VL)\s*(\d{1,2})\b" if cmd == "/tractor" else r"\b(BA)\s*(\d{1,2})\b", t)
        sin_internos = re.sub(r"\b(TR|VL|BA)\s*\d+", " ", t)
        patente = next((w for w in re.findall(r"[A-Z0-9]+", sin_internos) if RE_PATENTE.match(w)), None)
        sin_patentes = re.sub(r"[A-Z]{2}\d{3}[A-Z]{2}|[A-Z]{3}\d{3}", " ", sin_internos)
        ejes = re.search(r"\b([2-9])\b" if cmd == "/tractor" else r"\b([1-4])\b", sin_patentes)
        ejemplo = "TR32 AF878MF 3" if cmd == "/tractor" else "BA20 AE933RF 3"
        if not interno or not patente:
            return None, f"falta el interno o la patente (ej: {ejemplo})"
        if not ejes:
            return None, f"faltan los ejes al final (ej: {ejemplo})"
        nombre = f"{interno.group(1)}{int(interno.group(2)):02d}"
        if cmd == "/tractor":
            return {"op": "tractor", "tr": nombre, "dominio": patente, "ejes": int(ejes.group(1))}, None
        return {"op": "batea", "ba": nombre, "dominio": patente, "ejes": int(ejes.group(1))}, None

    def _chofer_nuevo_en_pedido(self, chat, texto):
        """Solo Marcelo: «guia a San Martin, Pepe Honguito 14256389 TR32 BA20» con un DNI que no está en la
        flota carga al chofer (con el alta aprobada) y el pedido sigue con él. El nombre son las palabras
        pegadas al DNI."""
        if not (interpretar(texto, self._flota_con_canteras()) or Pedido()).pide_guia:
            return None
        for hallado in re.finditer(r"\b\d{1,2}\.?\d{3}\.?\d{3}\b", texto):
            dni = re.sub(r"\D", "", hallado.group(0))
            if chofer_por_dni(self.flota, dni):
                continue
            nombre = self._nombre_junto_al_dni(texto, hallado)
            if len(nombre) < 2:
                self.tg.enviar(chat, f"El DNI {dni} no está en la flota. Para cargarlo poné nombre y apellido "
                               f"pegados al DNI, ej: Pepe Honguito {dni}")
                return None
            cambio = {"op": "chofer", "dni": dni, "nombre": " ".join(nombre).upper()}
            self._guardar_cambio(chat, "/chofer", cambio, True)
            return dni
        return None

    def _nombre_junto_al_dni(self, texto, hallado):
        """Las palabras de antes del DNI (o, si no hay, las de después), sin cruzar una coma ni un
        interno, un destino o una palabra del pedido."""
        corte = {"guia", "a", "al", "para", "de", "desde", "hasta", "con", "chofer", "dni", "va", "maneja", "y",
                 "lo", "la", "el", "en", "hacia", "por"}
        corte |= {w for lugar in self.flota["lugares"].values() for a in lugar["alias"] for w in normalizar(a).split()}
        corte |= {w for c in self._canteras().values() for a in c["alias"] for w in normalizar(a).split()}

        def tomar(palabras):
            nombre = []
            for w in palabras:
                limpio = normalizar(w)
                if (not re.fullmatch(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ'.-]{2,}", w) or limpio in corte
                        or re.fullmatch(r"(tr|vl|ba)\d*", limpio) or len(nombre) == 4):
                    break
                nombre.append(w.strip(".").upper())
            return nombre

        antes = re.split(r"[,;\n]", texto[:hallado.start()])[-1].split()
        nombre = list(reversed(tomar(reversed(antes))))
        if len(nombre) < 2:
            nombre = tomar(re.split(r"[,;\n]", texto[hallado.end():])[0].split())
        return nombre

    def _lugar_nuevo(self, uid, chat, arg):
        """/direcciones Nombre; dirección, departamento — un destino nuevo (o corrige uno, por el nombre)."""
        nombre, _, direccion = arg.replace("\n", ";").partition(";")
        nombre, direccion = " ".join(nombre.split()), " ".join(direccion.split()).strip(" ;")
        piezas = [x.strip() for x in direccion.split(",") if x.strip()]
        provincias = {"mendoza", "san juan", "san luis", "neuquen", "la rioja", "cordoba"}
        provincia = piezas.pop() if piezas and normalizar(piezas[-1]) in provincias else "Mendoza"
        if not nombre or len(piezas) < 2:
            return self.tg.enviar(chat, "Así: /direcciones Nombre; dirección, departamento\n"
                                  "Ej: /direcciones Obra Maipú; Ruta 60 Km 5, Maipú")
        clave = normalizar(nombre).replace(" ", "_")
        alias = list(dict.fromkeys([normalizar(nombre), re.sub(r"^(planta|obra|cantera) ", "", normalizar(nombre))]))
        ajeno = next((self._lugar(k) for k, lugar in self.flota["lugares"].items() if k != clave
                      and set(alias) & {normalizar(a) for a in lugar["alias"]}), None)
        if ajeno:
            return self.tg.enviar(chat, f"«{nombre}» se confunde con {ajeno}: usá otro nombre.")
        cambio = {"op": "lugar", "clave": clave, "nombre": nombre, "alias": alias, "provincia": provincia,
                  "depto": piezas[-1], "direccion": ", ".join(piezas + [provincia]), "buscar": [piezas[0].upper()]}
        return self._guardar_cambio(chat, "/direcciones", cambio, clave not in self.flota["lugares"], uid)

    def _cantera_nueva(self, uid, chat, arg):
        """/cantera 30-12345678-9 FRETTES HNOS S.A. (o la razón social primero): la deja cargada y aprobada."""
        numero, razon_social = leer_identificacion(arg)
        if not numero:
            hallado = re.search(r"\d[\d .\-]{8,}\d", arg)
            numero = re.sub(r"\D", "", hallado.group(0)) if hallado else ""
            razon_social = re.sub(r"\bcuit\b:?", " ", arg.replace(hallado.group(0), " ") if hallado else arg,
                                  flags=re.I)
        razon_social = " ".join(razon_social.upper().split()).strip(" ,-")
        if len(numero) != 11 or not cuit_valido(numero):
            return self.tg.enviar(chat, f"El CUIT {formatear_cuit(numero) if len(numero) == 11 else numero} no es "
                                  "válido (son 11 números y el último es el verificador): revisalo.\n"
                                  "Así: /cantera 30-12345678-9 FRETTES HNOS S.A.")
        de_lugares = {w for lugar in self.flota["lugares"].values() for a in lugar["alias"] for w in normalizar(a).split()}
        alias = [a for a in alias_de_razon_social(razon_social) if a not in de_lugares]
        if not alias:
            return self.tg.enviar(chat, "Mandame la razón social junto al CUIT, ej: /cantera 30-12345678-9 FRETTES HNOS S.A.")
        clave = next((k for k, v in self._canteras().items()
                      if v.get("cuit") == numero or set(alias) & {normalizar(a) for a in v["alias"]}), alias[0])
        cambio = {"op": "cantera", "clave": clave, "nombre": razon_social.title(), "alias": alias,
                  "cuit": numero, "razon_social": razon_social}
        if not any(v.get("cuit") == numero for v in self.estado.d["canteras"].values()):
            self.estado.d["altas_listas"][f"cuit:{numero}"] = datetime.now(G.ART).isoformat(timespec="minutes")
        return self._guardar_cambio(chat, "/cantera", cambio, True, uid)

    def _parejas(self, chat, arg=""):
        """Cuenta los viajes de cada conjunto tractor+batea y propone los que conviene registrar como
        propios en Mis Camiones. La web no deja repetir una batea con otro tractor, así que cada
        tractor registrado «ata» su batea: con 8 tractores y 8 bateas se pueden registrar 8 conjuntos,
        no las 64 combinaciones. Lo que pase por un conjunto registrado sale propio; el resto, terceros."""
        hallado = re.search("[0-9]{1,2}", arg or "")
        meses = int(hallado.group()) if hallado else 3
        meses = min(max(meses, 1), 24)
        try:
            self.sistema.login()
            guias, camiones = self.sistema.guias(n=1000), self.sistema.camiones()
        except ErrorSistema as e:
            return self.tg.enviar(chat, f"No pude leer las guías del sistema: {e}")
        corte = (datetime.now(G.ART) - timedelta(days=31 * meses)).isoformat()[:10]
        de_tractor = {t["dominio"]: k for k, t in self.flota["tractores"].items()}
        de_batea = {d: b for b, d in self.flota["bateas"].items()}
        cuenta, usadas, ajenas = {}, 0, 0
        for g in guias:
            if (g.get("createdAt") or g.get("diaMovimiento") or "")[:10] < corte:
                continue
            cam = g.get("camion") or {}
            tr = de_tractor.get(str(g.get("dominio") or cam.get("patentePrincipal") or "").upper())
            ba = de_batea.get(str(cam.get("patenteAcoplado") or "").upper())
            if not tr or not ba:
                ajenas += 1
                continue
            usadas += 1
            cuenta[(tr, ba)] = cuenta.get((tr, ba), 0) + 1
        if not cuenta:
            return self.tg.enviar(chat, f"En los últimos {meses} meses no encontré guías con un tractor y una "
                                  f"batea de la flota ({ajenas} guías no las pude identificar).")
        orden = sorted(cuenta.items(), key=lambda x: (-x[1], x[0]))
        registradas = {(k, b) for k, tt in self.flota["tractores"].items() for b, bd in self.flota["bateas"].items()
                       if any({str(v).upper() for v in c.values() if isinstance(v, str)} >= {tt["dominio"], bd}
                              for c in camiones)}
        tr_tomados, ba_tomadas, elegidos = set(), set(), []
        for (tr, ba), n in orden:
            if tr in tr_tomados or ba in ba_tomadas:
                continue
            tr_tomados.add(tr)
            ba_tomadas.add(ba)
            elegidos.append(((tr, ba), n))
        cubre = sum(n for _, n in elegidos)
        lineas = [f"🔗 Conjuntos de los últimos {meses} meses ({usadas} guías de la flota"
                  + (f", {ajenas} sin identificar" if ajenas else "") + ")",
                  "",
                  f"Para cargar en Mis Camiones (cada batea entra en un solo camión), estos {len(elegidos)}:"]
        lineas += [f"{i}. {tr} + {ba} · {n} viaje{'s' if n != 1 else ''}"
                   + (" · ya registrado" if (tr, ba) in registradas else "")
                   for i, ((tr, ba), n) in enumerate(elegidos, 1)]
        lineas.append(f"Cubren {cubre} de {usadas} viajes ({cubre * 100 // usadas}%): el resto sale como "
                      "terceros, con las patentes a mano, y funciona igual.")
        afuera = [f"{tr}+{ba} ({n})" for (tr, ba), n in orden if ((tr, ba), n) not in elegidos]
        if afuera:
            lineas += ["", "Combinaciones que quedan afuera: " + ", ".join(afuera[:12])
                       + (f" y {len(afuera) - 12} más" if len(afuera) > 12 else "")]
        faltan = sorted(k for k, _ in elegidos if k not in registradas)
        if faltan:
            lineas += ["", "Falta registrar: " + ", ".join(f"{a}+{b}" for a, b in faltan)]
        return self.tg.enviar(chat, "\n".join(lineas))

    def _deshacer(self, chat):
        """Saca el último cambio de flota. La flota base (el secreto FLOTA_JSON) nunca se tocó, así que
        alcanza con borrar el último cambio guardado y volver a aplicar los que quedan."""
        cambios = self.estado.d["flota_cambios"]
        pendiente = self.estado.d["flota_pend"].pop(str(chat), None)  # un /batea esperando los ejes se cancela
        if not cambios:
            self.estado.guardar()
            return self.tg.enviar(chat, ("Listo, cancelé el cambio que estaba esperando los ejes."
                                         if pendiente else "No hay ningún cambio de flota para deshacer."))
        c = cambios.pop()
        lote = [c]
        while c.get("lote") and cambios and cambios[-1].get("lote") == c["lote"]:  # la lista entera
            lote.insert(0, cambios.pop())
        self.flota = aplicar_cambios(self.flota_base, cambios)
        self.estado.guardar()
        quedan = f"Quedan {len(cambios)} cambios guardados." if cambios else "No queda ningún cambio guardado."
        que = (self._describir_cambio(c) if len(lote) == 1 else
               f"la lista de {len(lote)}: " + "; ".join(self._describir_cambio(x) for x in lote))
        return self.tg.enviar(chat, f"↩️ Deshecho: {que}\n{quedan} Todo: /flota todo")

    @staticmethod
    def _describir_cambio(c):
        cuando = f" (del {c['cuando'][8:10]}/{c['cuando'][5:7]} {c['cuando'][11:16]})" if c.get("cuando") else ""
        textos = {"chofer": lambda: f"el chofer {c['nombre']} (DNI {c['dni']})",
                  "batea": lambda: f"la batea {c['ba']} ({c['dominio']})",
                  "baja": lambda: f"la baja de la batea {c['ba']}",
                  "tractor": lambda: f"el tractor {c['tr']} ({c.get('dominio') or 'sin patente'})",
                  "conjunto": lambda: f"el chofer del tractor {c['tr']}",
                  "lugar": lambda: f"la dirección {c['nombre']}",
                  "cantera": lambda: f"la cantera {c['razon_social']}"}
        hacer = textos.get(c.get("op"))
        return (hacer() if hacer else f"el cambio «{c.get('op')}»") + cuando

    def _preguntar_ejes(self, chat, cambio, pregunta, opciones):
        """Los ejes no se adivinan: de ellos salen la tara, el neto y el bruto de la guía."""
        self.estado.d["flota_pend"][str(chat)] = cambio
        self.estado.guardar()
        return self.tg.enviar(chat, f"{pregunta} Tocá uno o escribí el número.",
                              botones=[[(f"{n} ejes", f"ejes:{n}") for n in opciones]])

    def _ejes_pendientes(self, chat, n):
        """Completa con los ejes el /batea o /tractor que quedó esperando."""
        cambio = self.estado.d["flota_pend"].pop(str(chat), None)
        if not cambio:
            return None
        cambio["ejes"] = n
        cmd = "/batea" if cambio["op"] == "batea" else "/tractor"
        nuevo = cmd == "/tractor" and cambio["tr"] not in self.flota["tractores"]
        return self._guardar_cambio(chat, cmd, cambio, nuevo)

    def _confirmacion(self, cmd, c, nuevo):
        """Una línea con lo que quedó (la flota entera se ve con /flota)."""
        if cmd == "/chofer":
            ya = any(x.get("op") == "chofer" and x["dni"] == c["dni"] for x in self.estado.d["flota_cambios"][:-1]) \
                or chofer_por_dni(self.flota_base, c["dni"])
            return f"✅ Chofer {'corregido' if ya else 'agregado'}: {c['nombre']} (DNI {c['dni']})"  # + el alta
        if cmd == "/direcciones":
            mapa = self._mapa(c["clave"])
            return (f"✅ Dirección {'corregida' if not nuevo else 'cargada'}: {c['nombre']} — {c['direccion']} "
                    f"(depto. {c['depto']}).{chr(10) + mapa if mapa else ''}\nLos choferes la nombran: "
                    f"{', '.join(c['alias'])}. Ojo: hasta que haya una guía a ese lugar, la primera te la consulto "
                    "para hacerla a mano (el bot copia los datos de la última guía).")
        if cmd == "/cantera":
            return (f"✅ Cantera cargada: {c['razon_social']} (CUIT {formatear_cuit(c['cuit'])}). Los choferes la "
                    f"nombran: {', '.join(c['alias'])}. Cuando la cantera mande /alta {formatear_cuit(c['cuit'])} "
                    f"{c['razon_social']}, entra sin que la apruebes.")
        mis_camiones = ("\nPara que salga como propio en la guía, cargalo también en Mis Camiones del sistema "
                        "(si no, sale como terceros). Todo: /flota")
        if cmd == "/batea":
            return f"✅ Batea {c['ba']} ({c['dominio']}) cargada, {ejes_batea(self.flota, c['ba'])} ejes." + mis_camiones
        if cmd == "/baja":
            return f"✅ Batea {c['ba']} dada de baja (y sacada de su conjunto). Todo: /flota"
        que = ("Tractor agregado" if nuevo else "Tractor actualizado") if cmd == "/tractor" else "Chofer del tractor"
        return f"✅ {que}: {self._linea_tractor(c['tr'])}" + mis_camiones

    def _linea_tractor(self, k):
        f = self.flota
        t = f["tractores"][k]
        chofer = self._chofer_probable(k)
        ejes = (f"{t['ejes_tractor']} ejes, sin batea" if t.get("sin_batea") else
                f"{t['ejes_tractor']} ejes (+3 de la batea = {t['ejes_tractor'] + 3})")
        return (f"{k} ({t['dominio']}) · {ejes} · "
                f"{chofer['nombre'].title() if chofer else 'sin chofer'}")

    def _texto_flota(self, que=""):
        """/flota sola da los números (el listado entero no entra cómodo en un mensaje); con
        tractores, bateas, choferes o todo, cada parte."""
        f = self.flota
        q = (que or "").strip().lower()
        if q.startswith(("tract", "vl")):
            return "\n".join(f"• {self._linea_tractor(k)}" for k in sorted(f["tractores"]))
        if q.startswith("bate"):
            lineas = [f"• {b} ({f['bateas'][b]}) · {ejes_batea(f, b)} ejes" for b in sorted(f["bateas"])]
            lineas.append("Van con cualquier tractor: la batea se dice en cada pedido.")
            if f.get("bateas_de_baja"):
                lineas.append("Dadas de baja: " + ", ".join(sorted(f["bateas_de_baja"])))
            return "\n".join(lineas)
        if q.startswith("chof"):
            dados = {v for v in self.estado.d["choferes"].values()}
            lineas = []
            empresas = sorted({c.get("empresa") or self.empresa for c in f["choferes"]},
                              key=lambda e: (normalizar(e) != normalizar(self.empresa), e))
            for c in sorted(f["choferes"], key=lambda c: (empresas.index(c.get("empresa") or self.empresa), c["nombre"])):
                if len(empresas) > 1 and (not lineas or lineas[-1].startswith("•")) and \
                        f"{(c.get('empresa') or self.empresa)}:" not in lineas:
                    lineas.append(f"{c.get('empresa') or self.empresa}:")
                sus = ", ".join(self._tractores_probables(c["dni"])) or "sin tractor"
                estado = ("" if c["dni"] in dados else " · alta lista, falta su /alta"
                          if c["dni"] in self.estado.d["altas_listas"] else " · sin Telegram")
                lineas.append(f"• {c['dni']} {c['nombre'].upper()} · {sus}{estado}")
            return "\n".join(lineas)
        if q.startswith("tod"):
            return "\n".join([self._texto_flota("tractores"), "", self._texto_flota("bateas"), "",
                           self._texto_flota("choferes")])
        de_baja = f" ({len(f['bateas_de_baja'])} de baja)" if f.get("bateas_de_baja") else ""
        return "\n".join([f"Tractores: {len(f['tractores'])} · Bateas: {len(f['bateas'])}{de_baja} · "
                       f"Choferes: {len(f['choferes'])}",
                       "Para verlos: /flota tractores · /flota bateas · /flota choferes · /flota todo"])

    def mandar_pdf(self, chat, guia_id, titulo, responder_a=None):
        """Manda el PDF de la guía como archivo. Si no sale, lo dice en el log y le avisa al admin."""
        try:
            return self.tg.enviar_documento(chat, self.sistema.link(guia_id), titulo, responder_a)
        except Exception as e:  # noqa: BLE001 - el link ya salió en el resumen: no se corta nada
            print(f"No salió el PDF de la guía {guia_id}: {e}", file=sys.stderr)
            self.tg.enviar(self.admin, f"⚠️ No pude mandar el PDF de la guía {guia_id} a Telegram: {e}"[:900]
                           + f"\nEl link: {self.sistema.link(guia_id)}")
            return None

    def _prueba(self, chat):
        """Prueba cada llamada que usa el bot y dice cuál falla. No crea nada."""
        lineas = []
        pasos = [("Sitio", lambda: f"versión {self.sistema.version().get('version')}"),
                 ("Login", lambda: f"usuario {self.sistema.login().get('razonSocial') or 'OK'}"),
                 ("Guías", lambda: self._resumen_guias(self.sistema.guias(n=50))),
                 ("Mis Camiones", lambda: f"{len(self.sistema.camiones())} registrados"),
                 ("Límites de carga", lambda: ", ".join(f"{c.get('nEjes')} ejes: {c.get('carga')} tn"
                                                        for c in self.sistema.cargas()) or "vacío")]
        for nombre, paso in pasos:
            try:
                lineas.append(f"✅ {nombre}: {paso()}")
            except (ErrorSistema, KeyError, TypeError, AttributeError) as e:
                lineas.append(f"❌ {nombre}: {e}")
                return self.tg.enviar(chat, "\n".join(lineas))
        lineas += ["", "Cómo sale cada tractor (Mis Camiones):"] + self._tractores_en_mis_camiones()
        lineas += ["", "Para una prueba real: /prueba guía a Tunuyán TR32 Martinez"]
        return self.tg.enviar(chat, "\n".join(lineas))

    def _tractores_en_mis_camiones(self):
        camiones = self.sistema.camiones()
        def patentes(c):
            return {str(v).upper() for v in c.values() if isinstance(v, str)}
        lineas = []
        for k in sorted(self.flota["tractores"]):
            t = self.flota["tractores"][k]
            con_tractor = [c for c in camiones if t["dominio"] in patentes(c)]
            registradas = sorted({b for b, d in self.flota["bateas"].items() if any(d in patentes(c) for c in con_tractor)})
            if registradas:
                estado = f"propio solo con {', '.join(registradas)}; con otra batea, terceros"
            elif con_tractor:
                estado = "propio sin batea" if t.get("sin_batea") else "terceros (registrado sin batea)"
            else:
                estado = "terceros (no está en Mis Camiones)"
            lineas.append(f"• {k} {t['dominio']}: {estado}")
        return lineas

    def _prueba_real(self, uid, chat, arg, m):
        """/prueba <pedido>: arma una guía de verdad y la emite directo, sin confirmaciones."""
        pedido = interpretar(arg, self._flota_con_canteras())
        if not pedido or not pedido.destino or not pedido.tractor:
            return self.tg.enviar(chat, "Para una prueba real decime destino, tractor y chofer, "
                                  "ej: /prueba guía a Tunuyán TR32 Martinez")
        dni = (pedido.chofer_dni or (self._chofer_probable(pedido.tractor) or {}).get("dni")
               or self.estado.d["choferes"].get(str(uid)))
        chofer = chofer_por_dni(self.flota, dni) if dni else None
        if not chofer:
            return self.tg.enviar(chat, "¿Quién maneja? Agregá el nombre o el DNI del chofer al /prueba.")
        clave = f"{chat}:{m['message_id']}"
        p = {"clave": clave, "chat": chat, "msg": m["message_id"], "uid": uid, "dni_cuenta": dni,
             "saludo": (m["from"].get("first_name") or "").split(" ")[0], "dni": chofer["dni"],
             "nombre": chofer["nombre"], "texto": arg, "creado": datetime.now(G.ART).isoformat(),
             "destino": pedido.destino, "origen": pedido.origen, "tractor": pedido.tractor, "batea": pedido.batea,
             "cantera": pedido.cantera, "avisos": pedido.avisos, "confirmado": True, "prueba": True,
             "estado": "nuevo"}
        self.estado.d["pedidos"][clave] = p
        return self._avanzar(p)

    @staticmethod
    def _resumen_guias(guias):
        if not guias:
            return "0 (no hay guías para copiar)"
        u = G.ultima(guias, lambda g: True)
        return (f"{len(guias)} leídas. Última: {u.get('dominio')} – {u.get('nombreApellido')} → "
                f"{u.get('destino')} ({(u.get('createdAt') or u.get('diaMovimiento') or '')[:10]})")

    # ---------- /mejora: pedidos de cambios al bot ----------

    def _quien(self, uid, m):
        """Cómo se presenta al que escribe: chofer, cantera o admin, más su nombre de Telegram."""
        tg = " ".join(x for x in (m["from"].get("first_name"), m["from"].get("last_name")) if x)
        if m["from"].get("username"):
            tg += f" (@{m['from']['username']})"
        if uid == self.admin:
            return f"Marcelo (admin) – Telegram: {tg}"
        dni = self.estado.d["choferes"].get(str(uid))
        chofer = chofer_por_dni(self.flota, dni) if dni else None
        if chofer:
            return f"chofer {chofer['nombre'].title()} – Telegram: {tg}"
        cantera = next((v for v in self.estado.d["canteras"].values() if v.get("uid") == uid), None)
        if cantera:
            return f"cantera {cantera['razon_social']} – Telegram: {tg}"
        return None

    def _mejora(self, uid, chat, arg, m):
        """/mejora <texto>: le avisa al admin y lo anota como issue en GitHub (etiqueta «mejora»)."""
        quien = self._quien(uid, m)
        if not quien:
            if m["chat"].get("type") == "private":
                return self.tg.enviar(chat, "Para pedir cambios primero tenés que estar dado de alta.\n" + AYUDA_ALTA)
            return
        texto = " ".join(arg.split())
        if not texto:
            return self.tg.enviar(chat, "Contame qué querés cambiar después de /mejora, ej: "
                                  "/mejora que me avise cuando sale la guía", m["message_id"])
        if not self._permitir(uid, "mejora", 10):
            return self.tg.enviar(chat, "Por hoy ya mandaste varios pedidos de cambio. Seguí mañana, "
                                  "o escribile directo a Marcelo.", m["message_id"])
        palabras = texto.split()
        titulo = " ".join(palabras[:8]) + ("…" if len(palabras) > 8 else "")
        if len(titulo) > 80:
            titulo = titulo[:79] + "…"
        fecha = datetime.now(G.ART).strftime("%d/%m/%Y %H:%M")
        cuerpo = f"{texto}\n\n---\nPedido por: {quien}\nFecha: {fecha} (hora de Argentina)\nLlegó por el bot de Telegram (/mejora)."
        issue, issue_error = None, "sin respuesta"
        if self.github:
            try:
                issue = self.github.crear_issue(titulo, cuerpo, ["mejora"])
            except Exception as e:  # noqa: BLE001 - si falla GitHub, el aviso al admin sale igual
                issue_error = f"{type(e).__name__}: {e}"
        anotado = (f"Anotado en GitHub: {issue}" if issue else
                   f"⚠️ No pude anotarlo en GitHub ({issue_error})" if self.github else
                   "⚠️ GitHub no está configurado: no quedó anotado como issue")
        if uid == self.admin:
            return self.tg.enviar(chat, f"✅ Mejora registrada. {anotado}", m["message_id"])
        self.tg.enviar(self.admin, f"💡 Pedido de mejora de {quien}:\n«{texto}»\n{anotado}")
        return self.tg.enviar(chat, "Recibido, se lo pasé a Marcelo.", m["message_id"])

    def _permitir(self, uid, que, por_dia):
        """Tope por persona y por día: ni avisos de alta ni issues de /mejora sin límite."""
        topes = self.estado.d.setdefault("topes", {})
        clave = f"{que}:{uid}"
        usado = topes.get(clave) or {}
        n = usado["n"] + 1 if usado.get("fecha") == hoy_art() else 1
        topes[clave] = {"fecha": hoy_art(), "n": n}
        return n <= por_dia

    def _alta(self, uid, chat, arg, m):
        """/alta DNI · /alta CUIL (chofer) · /alta CUIT RAZÓN SOCIAL (cantera o ripiera)."""
        numero, razon_social = leer_identificacion(arg)
        if len(numero) in (7, 8):
            return self._alta_chofer(uid, chat, numero, m)
        if len(numero) != 11:
            return self.tg.enviar(chat, AYUDA_ALTA)
        if not cuit_valido(numero):
            return self.tg.enviar(chat, f"El CUIT/CUIL {formatear_cuit(numero)} no es válido: revisá los números.")
        if razon_social:
            return self._alta_cantera(uid, chat, numero, razon_social, m)
        if chofer_por_dni(self.flota, numero[2:10]):
            return self._alta_chofer(uid, chat, numero[2:10], m)
        return self.tg.enviar(chat, "Si sos una cantera o ripiera, mandá el CUIT y la razón social juntos, ej: "
                              "/alta 30-12345678-9 ARIDOS EJEMPLO S.A.\nSi sos chofer, ese CUIL no está en la lista: "
                              "avisale a Marcelo.")

    def _alta_chofer(self, uid, chat, dni, m):
        chofer = chofer_por_dni(self.flota, dni)
        if not chofer:
            if uid != self.admin and self._permitir(uid, "alta", 5):
                quien = " ".join(x for x in (m["from"].get("first_name"), m["from"].get("last_name")) if x)
                # Se recuerda la cuenta: cuando lo carguen con /chofer queda dado de alta sin otro /alta
                self.estado.d["altas_sin_lista"][dni] = {"uid": uid, "chat": chat}
                for a in self._con_permiso("/chofer"):
                    self.tg.enviar(a, f"⚠️ «{quien}» quiso darse de alta con DNI {dni} y no está en la lista de "
                                   f"choferes.\nSi es chofer: /chofer {dni} NOMBRE APELLIDO y queda dado de alta "
                                   "(le aviso yo).")
            # La misma respuesta que con un DNI conocido: si no, probando DNIs se averigua quién es chofer.
            return self.tg.enviar(chat, "Listo, Marcelo tiene que aprobar tu alta. Te aviso.")
        if self.estado.d["choferes"].get(str(uid)) == chofer["dni"]:
            return self.tg.enviar(chat, f"Ya estás dado de alta, {chofer['nombre'].title()}.")
        if uid == self.admin:  # Marcelo probando: sin aprobación
            self.estado.d["choferes"][str(uid)] = chofer["dni"]
            return self.tg.enviar(chat, f"✅ Listo, para probar sos {chofer['nombre'].title()}. "
                                  "Pedí una guía como lo haría un chofer.")
        usuario = m["from"].get("username") or m["from"].get("first_name", "")
        if self.estado.d["altas_listas"].pop(chofer["dni"], None):  # lo cargaron con /chofer: ya aprobado
            self.estado.d["choferes"][str(uid)] = chofer["dni"]
            self.tg.enviar(self.admin, f"Alta: {chofer['nombre'].title()} entró con la cuenta de Telegram "
                           f"«{usuario}» (lo habían cargado con /chofer).")
            return self.tg.enviar(chat, self._bienvenida(chofer["dni"]))
        self.estado.d["altas"][str(uid)] = {"dni": chofer["dni"], "chat": chat}
        for a in self._con_permiso("alta"):
            self.tg.enviar(a, f"Alta pedida: {chofer['nombre']} (DNI {chofer['dni']}) desde "
                           f"la cuenta de Telegram «{usuario}». ¿La apruebo?",
                           botones=[[("✅ Aprobar", f"alta_ok:{uid}"), ("❌ Rechazar", f"alta_no:{uid}")]])
        return self.tg.enviar(chat, "Listo, Marcelo tiene que aprobar tu alta. Te aviso.")

    def _alta_cantera(self, uid, chat, cuit, razon_social, m):
        razon_social = " ".join(razon_social.upper().split())
        # Palabras que ya nombran un destino ("san martin") no sirven: "guía a San Martín" no es un retiro
        de_lugares = {w for lugar in self.flota["lugares"].values() for a in lugar["alias"] for w in normalizar(a).split()}
        alias = [a for a in alias_de_razon_social(razon_social) if a not in de_lugares]
        if not alias:
            return self.tg.enviar(chat, "Mandame la razón social completa después del CUIT, "
                                  "ej: /alta 30-12345678-9 ARIDOS EJEMPLO S.A.")
        # Si ya la conocemos (por CUIT o porque los choferes la nombran igual), se usa esa clave
        clave = next((k for k, v in self._canteras().items()
                      if v.get("cuit") == cuit or set(alias) & {normalizar(a) for a in v["alias"]}), None)
        clave = clave or alias[0]
        datos = {"uid": uid, "cuit": cuit, "razon_social": razon_social, "alias": alias}
        texto_cuit = f"{razon_social} (CUIT {formatear_cuit(cuit)})"
        if uid == self.admin:  # Marcelo probando: sin aprobación
            self.estado.d["canteras"][clave] = datos
            return self.tg.enviar(chat, f"✅ Listo, para probar recibís vos los pedidos de {texto_cuit}. "
                                  "Respondé sobre cada pedido con la guía (link, PDF o foto).")
        usuario = m["from"].get("username") or m["from"].get("first_name", "")
        if self.estado.d["altas_listas"].pop(f"cuit:{cuit}", None):  # la cargaron con /cantera: ya aprobada
            self.estado.d["canteras"][clave] = datos
            self.tg.enviar(self.admin, f"Alta: {texto_cuit} entró con la cuenta de Telegram «{usuario}» "
                           "(la habían cargado con /cantera).")
            return self.tg.enviar(chat, f"✅ Listo! Desde ahora te llegan acá los pedidos de guía de {self.empresa} para "
                                  f"{razon_social}. Respondé sobre cada pedido con la guía (link, PDF o foto) y se la "
                                  "paso al chofer.")
        self.estado.d["altas_cantera"][str(uid)] = dict(datos, clave=clave, chat=chat)
        conocida = "" if clave in (self.flota.get("canteras") or {}) else "\n(Es una cantera nueva para el bot.)"
        for a in self._con_permiso("alta"):
            self.tg.enviar(a, f"Alta de cantera: {texto_cuit}, desde la cuenta de Telegram «{usuario}». "
                           f"Los choferes la van a poder nombrar como: {', '.join(alias)}.{conocida}\n¿La apruebo?",
                           botones=[[("✅ Aprobar", f"cant_ok:{uid}"), ("❌ Rechazar", f"cant_no:{uid}")]])
        return self.tg.enviar(chat, f"Listo, {texto_cuit}. {self.empresa} tiene que aprobar el alta. Te aviso.")

    # ---------- botones ----------

    def _boton(self, q):
        """El Worker de Cloudflare, al instante del toque, cambia los botones por "⏳ En proceso… aguardá"
        (solo en privado o si el mensaje responde a quien tocó: la misma regla que `atender` en
        cloudflare/worker.js). Si acá el botón no se resuelve (no era para esa persona, el pedido ya no
        existe…), se devuelven los botones originales para que no quede un "⏳" para siempre."""
        self._boton_resuelto = False
        self._boton_atender(q)
        msg = q.get("message") or {}
        tapado = msg and (msg.get("chat", {}).get("type") == "private"
                          or (msg.get("reply_to_message") or {}).get("from", {}).get("id") == q["from"]["id"])
        if tapado and not self._boton_resuelto and q.get("data") != "espera" and msg.get("reply_markup"):
            self.tg.poner_botones(msg["chat"]["id"], msg["message_id"], msg["reply_markup"])

    def _boton_atender(self, q):
        uid, datos = q["from"]["id"], q.get("data", "")
        accion, _, clave = datos.partition(":")
        msg = q.get("message") or {}

        def listo(texto=None):
            self._boton_resuelto = True
            self.tg.responder_boton(q["id"], texto)
            if msg:
                self.tg.quitar_botones(msg["chat"]["id"], msg["message_id"])

        if accion == "grupo":
            if not self.puede(uid, "chofer"):
                return self.tg.responder_boton(q["id"], "Solo Marcelo.")
            listo()
            return self._aviso_grupo(uid, clave)
        if accion == "ejes":
            if not (self.puede(uid, "batea") or self.puede(uid, "tractor")):
                return self.tg.responder_boton(q["id"], "Solo Marcelo carga la flota.")
            listo()
            if self._ejes_pendientes(msg.get("chat", {}).get("id", uid), int(clave)) is None:
                self.tg.enviar(uid, "Ese pedido de ejes ya se resolvió. Volvé a mandar /batea o /tractor.")
            return
        if accion in ("alta_ok", "alta_no", "cant_ok", "cant_no"):
            if not self.puede(uid, "alta"):
                return self.tg.responder_boton(q["id"], "Solo Marcelo puede aprobar.")
            listo()
            por = "" if uid == self.admin else f" (lo hizo {self._nombre_ayudante(uid)})"
            avisar = sorted({self.admin, uid})  # el que tocó el botón y, si fue un ayudante, también Marcelo

            def contar(texto):
                for a in avisar:
                    self.tg.enviar(a, texto + por)

            if accion.startswith("alta"):
                alta = self.estado.d["altas"].pop(clave, None)
                if not alta:
                    return self.tg.enviar(uid, "Esa alta ya la resolvió otro.") if uid != self.admin else None
                if accion == "alta_ok":
                    self.estado.d["choferes"][clave] = alta["dni"]
                    nombre = chofer_por_dni(self.flota, alta["dni"])["nombre"].title()
                    self.tg.enviar(alta["chat"], self._bienvenida(alta["dni"]))
                    return contar(f"Alta aprobada: {nombre}.")
                self.tg.enviar(alta["chat"], "Tu alta no fue aprobada. Hablá con Marcelo.")
                return contar("Alta rechazada.")
            alta = self.estado.d["altas_cantera"].pop(clave, None)
            if not alta:
                return self.tg.enviar(uid, "Esa alta ya la resolvió otro.") if uid != self.admin else None
            nombre = alta["razon_social"]
            if accion == "cant_ok":
                self.estado.d["canteras"][alta["clave"]] = {k: alta[k] for k in ("uid", "cuit", "razon_social", "alias")}
                self.tg.enviar(alta["chat"], f"✅ Listo! Desde ahora te llegan acá los pedidos de guía de {self.empresa} "
                               f"para {nombre}. Respondé sobre cada pedido con la guía (link, PDF o foto) y se la "
                               "paso al chofer.")
                return contar(f"{nombre} quedó conectada al bot.")
            self.tg.enviar(alta["chat"], f"No fue aprobado. Hablá con {self.empresa}.")
            return contar(f"Rechazado: {nombre}.")

        if accion == "reenviar_app":
            if uid != self.admin:
                return self.tg.responder_boton(q["id"], "Solo Marcelo.")
            listo()
            return self._reenviar_app(msg.get("chat", {}).get("id", uid), clave)
        if accion in ("pdfs_dia", "links_dia"):
            if uid != self.admin:
                return self.tg.responder_boton(q["id"], "Solo Marcelo.")
            emitidas_dia = sorted(
                [x for x in self.estado.d["pedidos"].values()
                 if x["estado"] == "emitida" and x.get("guia_id") and x["creado"][:10] == clave],
                key=lambda x: x["creado"])
            if not emitidas_dia:
                return self.tg.responder_boton(q["id"], "No hay guías emitidas ese día.")
            dest_chat = msg.get("chat", {}).get("id", uid)
            listo()
            if accion == "pdfs_dia":
                self.tg.enviar(dest_chat, f"Te mando {len(emitidas_dia)} PDFs...")
                for pe in emitidas_dia:
                    self.mandar_pdf(dest_chat, pe["guia_id"],
                                   f"Guía – {pe['nombre'].title()} → {self._lugar(pe.get('destino', '?'))} ({pe['creado'][11:16]})")
            else:
                lineas = [f"Links de guías del {clave}:"]
                for pe in emitidas_dia:
                    lineas.append(f"• {pe['nombre'].title()} → {self._lugar(pe.get('destino', '?'))} ({pe['creado'][11:16]})")
                    lineas.append(f"  {self.sistema.link(pe['guia_id'])}")
                self.tg.enviar(dest_chat, "\n".join(lineas))
            return

        p = self.estado.d["pedidos"].get(clave)
        if not p:
            return self.tg.responder_boton(q["id"])
        chofer = chofer_por_dni(self.flota, p["dni"])
        lugar_elegido = accion.startswith(("org=", "dest="))
        if accion in ("si", "chofer", "conj", "org", "dest") or lugar_elegido or accion.startswith("va"):
            if uid != p["uid"]:
                return self.tg.responder_boton(q["id"], "Este botón es para el que pidió la guía.")
            # El destino también se puede elegir cuando el bot lo está preguntando, antes de la confirmación.
            esperados = ("confirmar", "esperando_destino") if accion.startswith("dest") else ("confirmar",)
            if p["estado"] not in esperados:
                return listo()
            listo()
            if accion in ("org", "dest"):
                que = "¿Desde dónde sale?" if accion == "org" else "¿A qué destino va?"
                otro = p["destino"] if accion == "org" else self._origen_de(p)
                return self.tg.enviar(p["chat"], f"{que} Tocá una dirección:", p["msg"],
                                      botones=self._botones_lugares(p, accion, excluir=otro))
            if lugar_elegido:
                campo, _, donde = accion.partition("=")
                p["origen" if campo == "org" else "destino"] = donde
                p["confirmado"] = False  # cambió el viaje: se vuelve a confirmar
                return self._avanzar(p)
            if accion == "si":
                p["confirmado"] = True
                return self._avanzar(p)
            if accion == "chofer":
                p["estado"] = "esperando_chofer"
                return self.tg.enviar(p["chat"], "¿Quién maneja? Escribí el nombre y apellido o el DNI del chofer.", p["msg"])
            if accion == "conj":
                p["tractor"] = p["batea"] = None
                p["estado"] = "esperando_conjunto"
                return self.tg.enviar(p["chat"], "¿Con qué tractor y batea? Respondé ej: TR21 BA15", p["msg"])
            otro = chofer_por_dni(self.flota, accion[2:])  # "Va <chofer habitual del conjunto>"
            if otro:
                p["dni"], p["nombre"], p["confirmado"] = otro["dni"], otro["nombre"], True
            return self._avanzar(p)
        if accion in ("emitir", "cancelar"):
            if uid != self.admin:
                return self.tg.responder_boton(q["id"], "Solo Marcelo puede decidir esto.")
            listo()
            if p["estado"] not in ("consultar_admin", "reintentar"):
                return
            if accion == "emitir":
                return self._emitir(p, chofer, aprobado=True)
            p["estado"] = "cancelado"
            self.tg.enviar(self.admin, "Pedido cancelado.")
            return self.tg.enviar(p["chat"], "Marcelo revisó tu pedido: esta guía no sale por el bot. Hablá con él.",
                                  p["msg"])
        if accion == "libre_dest" and p:
            if uid != p["uid"]:
                return self.tg.responder_boton(q["id"], "Este botón es para el que pidió la guía.")
            if p["estado"] not in ("confirmar", "esperando_destino"):
                return listo()
            listo()
            p["destino"] = None
            p["destino_libre"] = None
            p["estado"] = "esperando_destino"
            self.estado.guardar()
            return self.tg.enviar(p["chat"], "Escribí la dirección del destino particular (calle y número, o referencia):",
                                  p["msg"])
        if accion.startswith("depto=") and p:
            if uid != p["uid"]:
                return self.tg.responder_boton(q["id"], "Este botón es para el que pidió la guía.")
            if p["estado"] != "esperando_depto":
                return listo()
            depto = accion[6:]
            listo()
            libre = p.get("destino_libre") or {}
            libre["depto"] = depto
            libre["nombre"] = f"{libre.get('direccion', '')[:50]}, {depto}"
            libre["provincia"] = "Mendoza"
            p["destino_libre"] = libre
            p["destino"] = "#libre"
            p["confirmado"] = False
            self.estado.guardar()
            return self._avanzar(p)
        if accion == "guardar_libre":
            if uid != self.admin:
                return self.tg.responder_boton(q["id"], "Solo Marcelo puede guardar destinos.")
            if not p:
                return self.tg.responder_boton(q["id"], "No encontré ese pedido.")
            listo()
            return self._guardar_libre_como_lugar(uid, msg.get("chat", {}).get("id", uid), clave)
        self.tg.responder_boton(q["id"])

    # ---------- destino particular (dirección libre) ----------

    def _detectar_depto(self, texto):
        """Detecta un departamento de Mendoza en un texto de dirección. None si no hay."""
        t = normalizar(texto)
        for d in DEPTOS_MZA:
            if re.search(rf'\b{re.escape(normalizar(d))}\b', t):
                return d
        return None

    def _botones_deptos(self, clave):
        op = [(d, f"depto={d}:{clave}") for d in DEPTOS_MZA]
        return [op[i:i + 3] for i in range(0, len(op), 3)]

    def _iniciar_destino_libre(self, p, chat, texto, msg_id):
        # Quitar la palabra "DESTINO" inicial si el chofer la incluyó
        dir_texto = re.sub(r'^DESTINO\s+', '', " ".join(texto.split()).upper())
        depto = self._detectar_depto(dir_texto)
        libre = {"nombre": dir_texto[:50], "direccion": dir_texto,
                 "buscar": [dir_texto[:50]], "alias": [normalizar(dir_texto)[:50]],
                 "provincia": "Mendoza"}
        if depto:
            # El texto ya tiene departamento: completar sin preguntar
            libre["depto"] = depto
            libre["nombre"] = f"{dir_texto[:50]}, {depto}"
            p["destino_libre"] = libre
            p["destino"] = "#libre"
            p["confirmado"] = False
            self.estado.guardar()
            return self._avanzar(p)
        p["destino_libre"] = libre
        p["estado"] = "esperando_depto"
        self.estado.guardar()
        return self.tg.enviar(chat, f"Dirección: {dir_texto[:60]}\n¿En qué departamento queda? Tocá uno o escribilo:",
                              msg_id, botones=self._botones_deptos(p["clave"]))

    def _completar_destino_libre(self, p, chat, texto):
        depto = self._detectar_depto(texto) or " ".join(texto.split()).title()
        libre = p.get("destino_libre") or {"nombre": "Destino particular", "buscar": [], "alias": [],
                                           "direccion": "", "provincia": "Mendoza"}
        libre["depto"] = depto
        libre["nombre"] = f"{libre.get('direccion', '')[:50]}, {depto}"
        libre["provincia"] = "Mendoza"
        p["destino_libre"] = libre
        p["destino"] = "#libre"
        p["confirmado"] = False
        self.estado.guardar()
        return self._avanzar(p)

    def _guardar_libre_como_lugar(self, uid, chat, clave_pedido):
        """Convierte el destino libre de un pedido en un lugar predefinido (botón admin / /editar)."""
        p = self.estado.d["pedidos"].get(clave_pedido)
        if not p or not p.get("destino_libre", {}).get("depto"):
            return self.tg.enviar(chat, "No encontré ese destino con departamento.")
        libre = p["destino_libre"]
        depto = libre["depto"]
        direccion = libre.get("direccion", "").strip()
        partes = [x.strip() for x in direccion.split(",") if x.strip()]
        # Quitar el departamento si ya está al final (auto-detección) para no duplicarlo
        if partes and normalizar(partes[-1]) == normalizar(depto):
            partes = partes[:-1]
        partes.append(depto)
        if len(partes) < 2:
            partes.insert(0, depto)
        nombre = partes[0][:50]
        arg = f"{nombre}; {', '.join(partes)}"
        if libre.get("provincia") and normalizar(libre["provincia"]) != "mendoza":
            arg += f", {libre['provincia']}"
        return self._lugar_nuevo(uid, chat, arg)

    # ---------- lógica del pedido ----------

    # Conjuntos PROBABLES, no fijos: tractor, batea y chofer cambian seguido, así que lo que el bot
    # propone sale del historial de guías emitidas (las de los últimos 60 días que guarda el estado).
    # Lo cargado en la flota (/conjunto, /tractor ... Torres) queda solo para cuando no hay viajes.

    def _viajes(self):
        """Las guías emitidas por el bot, de la más nueva a la más vieja."""
        return sorted((p for p in self.estado.d["pedidos"].values()
                       if p["estado"] == "emitida" and p.get("tractor") and p.get("dni")),
                      key=lambda p: p["creado"], reverse=True)

    def _chofer_probable(self, tractor):
        """El que manejó ese tractor en su último viaje; sin viajes, el de la flota."""
        ultimo = next((v for v in self._viajes() if v["tractor"] == tractor), None)
        if ultimo:
            return chofer_por_dni(self.flota, ultimo["dni"])
        return dueño_habitual(self.flota, tractor)

    def _tractores_probables(self, dni):
        """Los tractores que manejó en sus últimos viajes (el más reciente primero), salvo los que
        después agarró otro chofer. Si nunca viajó por el bot, los de la flota."""
        suyos = []
        for v in self._viajes():
            if v["dni"] == dni and v["tractor"] not in suyos and v["tractor"] in self.flota["tractores"]:
                suyos.append(v["tractor"])
        if not suyos:
            return tractores_de(self.flota, dni)
        return [t for t in suyos if (self._chofer_probable(t) or {}).get("dni") == dni]

    def _tractor_es_suyo(self, tractor, dni):
        probable = self._chofer_probable(tractor or "")
        return probable is None or probable["dni"] == dni

    def _pedido_abierto(self, uid):
        abiertos = [p for p in self.estado.d["pedidos"].values() if p["uid"] == uid and p["estado"] in ESPERANDO]
        return max(abiertos, key=lambda p: p["creado"]) if abiertos else None

    def _lugar(self, clave):
        return self.flota["lugares"][clave]["nombre"]

    def _direccion(self, clave):
        """La dirección escrita del lugar, normalizada, para comparar dos lugares. Planta Luján y la
        ripiera comparten dirección: un viaje entre las dos no es un viaje."""
        escrita = (self.flota["lugares"].get(clave) or {}).get("direccion")
        return normalizar(escrita) if escrita else None

    def _mapa(self, clave):
        """Link para abrir la dirección en Google Maps. Si el lugar trae `maps`, se usa ese (así se
        puede pegar el link exacto del punto); si no, se arma una búsqueda con la dirección."""
        lugar = self.flota["lugares"].get(clave) or {}
        if lugar.get("maps"):
            return lugar["maps"]
        texto = lugar.get("direccion") or " ".join([(lugar.get("buscar") or [""])[0],
                                                    lugar.get("depto") or "", lugar.get("provincia") or ""])
        texto = " ".join(texto.split())
        return ("https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(texto)) if texto else None

    def _direcciones(self, chat, m=None):
        """Las direcciones precargadas, con el link al mapa. La puede pedir cualquiera dado de alta:
        al chofer le sirve para ir, y a Marcelo para controlar que estén bien escritas."""
        lineas = ["📍 Direcciones cargadas (tocá el link y se abre en el mapa)"]
        for k, lugar in self.flota["lugares"].items():
            if k == "#libre":
                continue
            lineas.append("")
            lineas.append(f"{lugar['nombre']}" + (f" · {lugar['empresa']}" if lugar.get("empresa") else ""))
            lineas.append(lugar.get("direccion")
                          or "(sin dirección escrita: la guía copia la de la última guía a ese lugar)")
            mapa = self._mapa(k)
            if mapa:
                lineas.append(mapa)
        iguales = [k for k, lugar in self.flota["lugares"].items() if lugar.get("misma_direccion_que")]
        if iguales:
            lineas += ["", "Ojo: " + ", ".join(self._lugar(k) for k in iguales) +
                       " comparte dirección con otro lugar, así que no se puede hacer una guía entre los dos."]
        return self.tg.enviar(chat, "\n".join(lineas), m["message_id"] if m else None)

    def _botones_lugares(self, p, que, excluir=None):
        """Las direcciones precargadas (flota["lugares"]), de a dos por fila, para elegir origen o destino."""
        op = [(f"📍 {l['nombre']}", f"{que}={k}:{p['clave']}")
              for k, l in self.flota["lugares"].items() if k not in (excluir, "#libre")]
        if que == "dest":
            op.append(("📍 Destino particular", f"libre_dest:{p['clave']}"))
        return [op[i:i + 2] for i in range(0, len(op), 2)]

    def _origen_de(self, p):
        """El origen del pedido: el elegido, o el de siempre del tractor."""
        return p["origen"] or (self.flota["tractores"].get(p["tractor"] or "") or {}).get("origen")

    def _ultima_batea(self, tractor):
        """La batea del último pedido emitido con ese tractor (solo de ayuda: no se usa sola)."""
        hechos = [p for p in self.estado.d["pedidos"].values()
                  if p.get("tractor") == tractor and p.get("batea") and p["estado"] == "emitida"]
        return max(hechos, key=lambda p: p["creado"])["batea"] if hechos else None

    def _conjunto(self, p):
        tr = self.flota["tractores"].get(p["tractor"] or "")
        if not tr:
            return None
        sin_batea = tr.get("sin_batea", False)
        ba = None if sin_batea else self.flota["bateas"].get(p["batea"] or "")
        if not sin_batea and not ba:
            return None
        et = tr.get("ejes_tractor")
        if et is None:  # flota sin pasar por aplicar_cambios: "ejes" es el total con su batea de siempre
            et = tr["ejes"] - (ejes_batea(self.flota, tr["batea"]) if tr.get("batea") and not sin_batea else 0)
        ejes = et + (0 if sin_batea else ejes_batea(self.flota, p["batea"]))
        return {"tractor": p["tractor"], "tractor_dominio": tr["dominio"], "ejes": ejes,
                "batea": None if sin_batea else p["batea"], "batea_dominio": ba, "origen_defecto": tr["origen"]}

    def _avanzar(self, p):
        if p.get("destino") == "#libre" and p.get("destino_libre"):
            self.flota["lugares"]["#libre"] = p["destino_libre"]
        chat, msg = p["chat"], p["msg"]
        chofer = chofer_por_dni(self.flota, p["dni"])
        hola = f"Hola {p['saludo']}!" if p.get("saludo") else "Hola!"

        if not p["destino"]:
            p["estado"] = "esperando_destino"
            return self.tg.enviar(chat, f"{hola} ¿A qué destino va? Tocá una dirección o escribila.", msg,
                                  botones=self._botones_lugares(p, "dest", excluir=self._origen_de(p)))

        if not p["tractor"]:
            propios = self._tractores_probables(chofer["dni"])
            con_viajes = any(v["dni"] == chofer["dni"] for v in self._viajes())
            # Con viajes se propone el último tractor (y se confirma); sin viajes y con varios en la flota
            # (ej. Torres: TR18 y TR14), se pregunta.
            if len(propios) > 1 and not con_viajes:
                p["estado"] = "esperando_conjunto"
                opciones = " o ".join(propios)
                return self.tg.enviar(chat, f"{hola} ¿Con qué tractor va {chofer['nombre'].title()}? {opciones}. "
                                      f"Respondé ej: {propios[0]}", msg)
            if propios:
                p["tractor"], p["probable"] = propios[0], True
        tr = self.flota["tractores"].get(p["tractor"] or "")
        if tr and not tr.get("sin_batea") and not p["batea"]:  # sin parejas fijas: la batea se dice en cada pedido
            ultima = self._ultima_batea(p["tractor"])
            if ultima and p.get("probable") and ultima in self.flota["bateas"]:
                # Ni tractor ni batea en el pedido: se propone el conjunto de su último viaje y se confirma
                p["batea"], p["confirmado"] = ultima, False
                return self._avanzar(p)
            p["estado"] = "esperando_conjunto"
            ayuda = f" (la última vez el {p['tractor']} fue con la {ultima})" if ultima else ""
            return self.tg.enviar(chat, f"{hola} ¿Con qué batea va el {p['tractor']}?{ayuda} Respondé ej: "
                                  f"{ultima or 'BA15'}", msg)
        c = self._conjunto(p)
        if not c:
            p["estado"] = "esperando_conjunto"
            if p["tractor"]:
                return self.tg.enviar(chat, f"No encuentro el conjunto {p['tractor'] or '?'} / {p['batea'] or '?'} en la "
                                      "lista de la flota. Mandame el tractor y la batea, ej: TR21 BA15", msg)
            return self.tg.enviar(chat, f"{hola} ¿Con qué tractor y batea va {chofer['nombre'].title()}? "
                                  "Respondé ej: TR21 BA15", msg)

        if not p["confirmado"]:
            return self._pedir_confirmacion(p, chofer, c, hola)
        if p["cantera"]:
            return self._pedir_a_cantera(p, chofer, c)
        # /prueba <pedido> de Marcelo: guía real sin confirmaciones (solo frenan las validaciones de la guía)
        return self._emitir(p, chofer, aprobado=bool(p.get("prueba")))

    def _pedir_confirmacion(self, p, chofer, c, hola):
        """Nada se emite ni se pide a una cantera sin que el que pidió confirme chofer, conjunto y viaje."""
        origen = (f"la cantera de {self._cantera(p['cantera'])['nombre']}" if p["cantera"]
                  else self._lugar(p["origen"] or c["origen_defecto"]))
        conjunto = f"{c['tractor']} ({c['tractor_dominio']})"
        if c["batea"]:
            conjunto += f" con {c['batea']} ({c['batea_dominio']})"
        lineas = [f"{hola} Antes de {'pedirla' if p['cantera'] else 'emitir la guía'}, confirmá:",
                  f"👤 Chofer: {chofer['nombre']} (DNI {chofer['dni']})",
                  f"🚛 {conjunto}, {c['ejes']} ejes",
                  f"📍 {origen} → {self._lugar(p['destino'])}"]
        mapa = self._mapa(p["destino"])
        if mapa:
            lineas.append(mapa)
        botones = [[("✅ Sí, es así", f"si:{p['clave']}")],
                   [("👤 Otro chofer", f"chofer:{p['clave']}"), ("🚛 Otro conjunto", f"conj:{p['clave']}")]]
        # Con una cantera de terceros el origen es la cantera: ahí no se cambia.
        cambiar = [("📍 Otro destino", f"dest:{p['clave']}")]
        if not p["cantera"]:
            cambiar.insert(0, ("📍 Otro origen", f"org:{p['clave']}"))
        botones.append(cambiar)
        if p.get("probable"):
            lineas.append("🔁 Es el conjunto de su último viaje: si cambió, tocá «Otro conjunto».")
        dueño = self._chofer_probable(c["tractor"])
        if dueño and dueño["dni"] != chofer["dni"]:
            lineas.append(f"⚠️ El {c['tractor']} suele ir con {dueño['nombre'].title()}.")
            botones.insert(1, [(f"👤 Va {dueño['nombre'].title()}", f"va{dueño['dni']}:{p['clave']}")])
        p["estado"] = "confirmar"
        return self.tg.enviar(p["chat"], "\n".join(lineas), p["msg"], botones=botones)

    # ---------- canteras de terceros (Frettes y otras): la guía la hace la cantera ----------

    def _canteras(self):
        """Canteras de la flota más las que se dieron de alta solas con /alta CUIT RAZÓN SOCIAL."""
        todas = {k: dict(v) for k, v in (self.flota.get("canteras") or {}).items()}
        for clave, reg in self.estado.d["canteras"].items():
            base = todas.setdefault(clave, {"nombre": reg["razon_social"].title(), "alias": []})
            base["alias"] = list(dict.fromkeys(list(base["alias"]) + reg.get("alias", [])))
            base.update(cuit=reg["cuit"], razon_social=reg["razon_social"])
        return todas

    def _cantera(self, clave):
        return self._canteras().get(clave) or {"nombre": clave, "alias": []}

    def _flota_con_canteras(self):
        return dict(self.flota, canteras=self._canteras())

    def _uid_cantera(self, clave):
        return (self.estado.d["canteras"].get(clave) or {}).get("uid")

    def _es_respuesta_de_cantera(self, m):
        uid = m["from"]["id"]
        claves = [k for k, v in self.estado.d["canteras"].items() if v.get("uid") == uid]
        if not claves or m["chat"].get("type") != "private" or (m.get("text") or "").startswith("/"):
            return False
        if uid != self.admin and str(uid) not in self.estado.d["choferes"]:
            return True  # una cantera solo le escribe al bot para mandar guías
        # Marcelo (o alguien que además es chofer) probando: solo si responde sobre un pedido de cantera
        ref = (m.get("reply_to_message") or {}).get("message_id")
        return any(p.get("cantera_msg") == ref for p in self.estado.d["pedidos"].values() if ref)

    def _pedir_a_cantera(self, p, chofer, c):
        """Arma el pedido en el formato de siempre y se lo manda a la cantera (Telegram o link de WhatsApp)."""
        cfg = self._cantera(p["cantera"])
        nombre = cfg["nombre"]
        p["estado"] = "cantera"
        linea = " - ".join([c["tractor_dominio"], c["batea_dominio"] or "SIN BATEA", f"{c['ejes']} EJES",
                            chofer["nombre"].upper(), chofer["dni"], self._lugar(p["destino"]).upper()])
        texto = f"Hola, buen día! Somos {self.empresa}{self._cuit_empresa()}. Necesitamos guía para retirar de su cantera:\n{linea}\nGracias!"
        destinatario = self._uid_cantera(p["cantera"])
        por_telegram = False
        if destinatario:
            try:
                enviado = self.tg.enviar(destinatario, texto + "\n\n(Respondé a este mensaje con la guía "
                                         "y se la paso al chofer.)")
                p["cantera_msg"] = (enviado or {}).get("message_id")
                por_telegram = True
            except RuntimeError as e:
                self.tg.enviar(self.admin, f"⚠️ No pude escribirle a {nombre} por Telegram: {e}")
        numero = "".join(ch for ch in str(cfg.get("whatsapp") or "") if ch.isdigit())
        whatsapp = f"https://wa.me/{numero}?text={urllib.parse.quote(texto)}" if numero and not por_telegram else None

        if por_telegram:
            al_chofer = f"Ya se la pedí a {nombre}; te paso la guía apenas contesten."
        elif whatsapp:
            al_chofer = f"Tocá este link y mandale el mensaje a {nombre} por WhatsApp (ya está escrito):\n{whatsapp}"
        else:
            al_chofer = "Le pasé los datos a Marcelo para que se la pida."
        self.tg.enviar(p["chat"], f"Es retiro de {nombre}: la guía la hace {nombre}. {al_chofer}\n{linea}", p["msg"])
        donde = (f"Se lo mandé a {nombre} por Telegram." if por_telegram
                 else "Le pasé al chofer el link de WhatsApp." if whatsapp
                 else f"{nombre} todavía no está conectada al bot (/alta con su CUIT): hay que pedírsela.")
        self.tg.enviar(self.admin, f"📋 Pedido para {nombre} de {p['nombre']}\n{linea}\n{donde}")

    def _de_cantera(self, m):
        """Lo que manda la cantera (link, PDF o foto de la guía) se le reenvía al chofer del pedido."""
        uid = m["from"]["id"]
        claves = {k for k, v in self.estado.d["canteras"].items() if v.get("uid") == uid}
        abiertos = [p for p in self.estado.d["pedidos"].values() if p["estado"] == "cantera" and p["cantera"] in claves]
        ref = (m.get("reply_to_message") or {}).get("message_id")
        p = next((x for x in abiertos if ref and x.get("cantera_msg") == ref), None)
        if p is None and len(abiertos) == 1:
            p = abiertos[0]
        if p is None:
            return self.tg.enviar(m["chat"]["id"], "Gracias! Para saber de qué chofer es, respondé (deslizá) "
                                  "sobre el mensaje del pedido." if abiertos else "No tengo pedidos pendientes.")
        self.tg.copiar(m["chat"]["id"], m["message_id"], p["chat"], responder_a=p["msg"])
        if p["chat"] != self.admin:
            self.tg.copiar(m["chat"]["id"], m["message_id"], self.admin)
        p["estado"] = "cantera_respondio"
        self.tg.enviar(m["chat"]["id"], f"Gracias! Se la pasé a {p['nombre'].title()}.")

    # ---------- emisión de guías propias ----------

    def _consultar(self, p, motivo, detalle=""):
        p["estado"], p["motivo"] = "consultar_admin", motivo[:500]
        self.tg.enviar(self.admin, f"❓ {motivo}\nPedido de {p['nombre']}: {p['texto']!r}\n\n{detalle}".strip(),
                       botones=[[("✅ Emitir", f"emitir:{p['clave']}"), ("❌ Cancelar", f"cancelar:{p['clave']}")]])
        if p["chat"] != self.admin:
            return self.tg.enviar(p["chat"], "Recibido. Marcelo tiene que revisar este pedido, te aviso.", p["msg"])

    def _a_mano(self, p, motivo):
        p["estado"], p["motivo"] = "a_mano", motivo[:500]  # queda en el estado para revisarlo sin Telegram
        botones = ([[("💾 Guardar como destino fijo", f"guardar_libre:{p['clave']}")]]
                   if p.get("destino") == "#libre" and p.get("destino_libre", {}).get("depto") else None)
        self.tg.enviar(self.admin, f"✋ No puedo emitir el pedido de {p['nombre']} ({p['texto']!r}): {motivo}\n"
                       "Hay que hacerla a mano en el sistema.", botones=botones)
        return self.tg.enviar(p["chat"], "Recibido. Esta guía la carga Marcelo, te aviso.", p["msg"])

    def _emitir(self, p, chofer, aprobado=False):
        c = self._conjunto(p)
        origen = p["origen"] or c["origen_defecto"]
        mismo = origen == p["destino"] or (self._direccion(origen)
                                           and self._direccion(origen) == self._direccion(p["destino"]))
        if mismo:
            return self._a_mano(p, "el origen y el destino son el mismo lugar (la misma dirección).")
        try:
            self.sistema.login()
            guias = self.sistema.guias()
            cargas, camiones = self.sistema.cargas(), self.sistema.camiones()
        except ErrorSistema as e:
            if e.caido:
                return self._esperar_mineria(p, e, aprobado)
            p["estado"], p["motivo"] = "consultar_admin", str(e)[:500]
            self.tg.enviar(self.admin, f"❌ Error con el sistema de guías: {e}\nEl pedido de {p['nombre']} queda pendiente.",
                           botones=[[("🔁 Reintentar", f"emitir:{p['clave']}"), ("❌ Cancelar", f"cancelar:{p['clave']}")]])
            self._avisar_al_chofer(p, "No pude entrar al sistema de guías (no es por tu pedido). Ya le avisé a "
                                   "Marcelo; te escribo cuando salga.")
            return
        self._mineria_volvio()

        base, g_origen, g_destino = G.buscar_plantillas(guias, self.flota, c, origen, p["destino"])
        if not base or not g_origen:
            return self._a_mano(p, f"no hay guías anteriores desde {self._lugar(origen)} para copiar.")
        if not g_destino:
            if p.get("destino") == "#libre":
                libre = p.get("destino_libre") or {}
                if libre.get("depto") and libre.get("direccion"):
                    # Dirección completa: construir g_destino sintético y continuar con la emisión normal
                    g_destino = {
                        "provinciaDestino": libre.get("provincia", "Mendoza"),
                        "depto": libre["depto"],
                        "localidadDestino": libre["depto"],
                        "destino": libre["direccion"],
                        "solicitadoPor": base.get("solicitadoPor", ""),
                    }
                else:
                    return self._a_mano(p, f"destino particular sin departamento: "
                                           f"{libre.get('direccion', '(sin dirección)')}.")
            else:
                return self._a_mano(p, f"nunca se emitió una guía a {self._lugar(p['destino'])}; la primera va a mano.")

        previa = G.ultima(guias, lambda g: g.get("dni") == chofer["dni"] and g.get("nombreApellido"))
        chofer = dict(chofer, nombre=previa["nombreApellido"] if previa else chofer["nombre"])
        lugar_d = self.flota["lugares"][p["destino"]]
        movimiento, de_ensayo = None, None
        if self.ensayo:
            movimiento = datetime.now(timezone.utc) + timedelta(minutes=self.diferido_min)
            de_ensayo = self._guia_de_ensayo()
        g = G.armar(de_ensayo or base, g_origen, g_destino, c, chofer, self.flota, cargas, camiones,
                    ahora=movimiento, lugar_destino=lugar_d)
        if de_ensayo:  # se edita la misma guía: conserva su identidad
            g["_id"] = de_ensayo["_id"]
            for k in ("createdAt", "numeroGuia"):
                if k in de_ensayo:
                    g[k] = de_ensayo[k]
        errores = G.validar(g, self.flota, c, chofer, ahora=movimiento, lugar_destino=lugar_d)
        texto = G.resumen(g, c, self._lugar(origen), self._lugar(p["destino"]))
        if p["avisos"]:
            texto += "\n⚠️ " + " ".join(p["avisos"])
        if errores:
            return self._a_mano(p, "\n• " + "\n• ".join(errores) + "\n\n" + texto)

        if self.ensayo:
            return self._guardar_ensayo(p, g, texto, editar=bool(de_ensayo))

        if not aprobado:
            hace_30 = datetime.now(timezone.utc) - timedelta(minutes=30)
            reciente = G.ultima(guias, lambda x: x.get("dominio") == c["tractor_dominio"]
                                and (x.get("createdAt") or "") >= hace_30.isoformat()[:19])
            if reciente:
                return self._consultar(p, "Ya hay una guía de este tractor en los últimos 30 minutos.", texto)
            if self.estado.d["pausa"]:
                return self._consultar(p, "Emisión automática en pausa.", texto)
            if p["avisos"]:
                return self._consultar(p, "El pedido trae algo raro.", texto)

        if not self.emitir and not p.get("prueba"):
            p["estado"] = "prueba"
            self.tg.enviar(self.admin, "🧪 MODO PRUEBA – esta guía NO se guardó:\n\n" + texto)
            return self.tg.enviar(p["chat"], "Recibido. (Bot en prueba: Marcelo carga la guía.)", p["msg"])

        p["estado"] = "emitiendo"
        self.estado.guardar()
        try:
            guia_id = self.sistema.crear(g)
        except ErrorSistema as e:
            rechazada = ": HTTP 4" in str(e)  # 4xx: el sistema la rechazó, seguro que no se creó
            p["estado"], p["motivo"] = ("rechazada" if rechazada else "revisar"), f"crear: {e}"[:500]
            self.estado.guardar()
            self.tg.enviar(self.admin, f"❌ El sistema rechazó la guía de {p['nombre']} (no se creó): {e}" if rechazada
                           else f"❌ Falló al guardar la guía de {p['nombre']}: {e}\n"
                           "Fijate en el sistema si se creó igual; no la reintento.")
            return self.tg.enviar(p["chat"], "Hubo un problema con la página de Minería al guardar tu guía. "
                                  "Ya le avisé a Marcelo; no la pidas de nuevo todavía.", p["msg"])
        p["estado"], p["guia_id"] = "emitida", guia_id
        self.estado.sumar_emitida()
        self.estado.guardar()
        if self.estado.emitidas_hoy() == GUIAS_DIA_ESTADISTICA + 1:  # una sola vez por día; no frena nada
            self.tg.enviar(self.admin, f"📊 Hoy ya van {GUIAS_DIA_ESTADISTICA + 1} guías emitidas. Es solo un aviso: "
                           "no hay tope, siguen saliendo.")
        self._avisar_a_la_app(p, g, c, guia_id, origen)
        link = self.sistema.link(guia_id)
        mapas = "\n".join(f"📍 {que}: {m}" for que, m in (("Origen", self._mapa(origen)),
                                                      ("Destino", self._mapa(p["destino"]))) if m)
        # Siempre va el resumen con el link, para controlar lo que salió (sobre todo si no se preguntó antes).
        # Cada entrega queda anotada en el pedido para /auditoria (si Telegram corta, queda en False).
        p["chofer_avisado"] = False
        self.tg.enviar(p["chat"], f"✅ Guía emitida\n{texto}\n{mapas}\n{link}", p["msg"])
        p["chofer_avisado"] = True
        doc = self.mandar_pdf(p["chat"], guia_id, f"Guía {guia_id} – {p['nombre']}", p["msg"])
        p["pdf_chofer"] = bool(doc)
        p["pdf_admin"] = bool(doc) and p["chat"] == self.admin  # si a Marcelo no le llega, /pdf solo lo reenvía
        if p["chat"] != self.admin:
            botones_admin = ([[("💾 Guardar como destino fijo", f"guardar_libre:{p['clave']}")]]
                             if p.get("destino") == "#libre" else None)
            self.tg.enviar(self.admin, f"✅ Guía emitida\n{texto}\n{mapas}\n{link}",
                           botones=botones_admin)
            # La copia de Marcelo también lleva el PDF: se copia el que recibió el chofer (sin volver a bajarlo).
            # Si el PDF no salió, mandar_pdf ya le avisó con el motivo.
            if doc:
                try:
                    self.tg.copiar(p["chat"], doc["message_id"], self.admin)
                    p["pdf_admin"] = True
                except (RuntimeError, OSError, KeyError):
                    p["pdf_admin"] = bool(self.mandar_pdf(self.admin, guia_id, f"Guía {guia_id} – {p['nombre']}"))
        self.estado.guardar()

    def _avisar_a_la_app(self, p, g, c, guia_id, origen):
        """Fase 3: le cuenta a la app de equipos que salió esta guía (un viaje más en su base). Mejor esfuerzo: la guía ya
        está emitida, así que ningún error de acá puede frenar nada. Anota el resultado en p["aviso_app"] para
        /auditoria y lo devuelve: "ok", "repetida" (la app ya la tenía) o "falló"."""
        if not self.aviso_app:
            return None
        try:
            cantera = p.get("cantera")
            cantera = cantera.get("nombre") if isinstance(cantera, dict) else cantera
            try:
                dia = datetime.fromisoformat(g["diaMovimiento"].replace("Z", "+00:00")).astimezone(G.ART).date().isoformat()
            except (KeyError, ValueError):
                dia = hoy_art()
            datos = {"guia_id": guia_id, "fecha": dia, "tractor": c["tractor"], "tractor_dominio": c["tractor_dominio"],
                     "batea": c.get("batea"), "batea_dominio": c.get("batea_dominio"), "dni": g.get("dni"),
                     "chofer": g.get("nombreApellido"), "ejes": c["ejes"], "neto": g.get("pesoNeto"), "bruto": g.get("peso"),
                     "origen": self._lugar(origen), "destino": self._lugar(p["destino"]), "cantera": cantera or None}
            r = self.aviso_app.avisar(datos)
            if not r:
                motivo = getattr(self.aviso_app, "ultimo_error", "") or "sin respuesta"
                print(f"Aviso a la app de equipos NO llegó (guía {guia_id}): {motivo}", file=sys.stderr)
                p["aviso_app"] = f"falló: {motivo}"[:200]
                return "falló"
            p["aviso_app"] = "repetida" if isinstance(r, dict) and r.get("repetida") else "ok"
            return p["aviso_app"]
        except Exception as e:  # noqa: BLE001
            print(f"Aviso a la app de equipos falló (guía {guia_id}): {type(e).__name__}: {e}", file=sys.stderr)
            p["aviso_app"] = f"falló: {type(e).__name__}: {e}"[:200]
            return "falló"

    # ---------- ensayo: una guía de prueba diferida que se edita en cada prueba ----------

    def _guia_de_ensayo(self):
        """La guía de ensayo si todavía se puede editar (la web deja editar hasta 5 h después del movimiento)."""
        gid = self.estado.d.get("guia_ensayo")
        if not gid:
            return None
        try:
            g = self.sistema.guia(gid)
        except ErrorSistema:
            return None
        try:
            mov = datetime.fromisoformat(str(g.get("diaMovimiento")).replace("Z", "+00:00"))
        except ValueError:
            return None
        if mov.tzinfo is None:
            mov = mov.replace(tzinfo=timezone.utc)
        return g if datetime.now(timezone.utc) - mov < timedelta(hours=4) else None

    def _guardar_ensayo(self, p, g, texto, editar):
        p["estado"] = "emitiendo"
        self.estado.guardar()
        try:
            if editar:
                self.sistema.actualizar(g)
                gid = g["_id"]
            else:
                gid = self.sistema.crear(g)
                self.estado.d["guia_ensayo"] = gid
        except ErrorSistema as e:
            p["estado"], p["motivo"] = "revisar", f"ensayo {'editar' if editar else 'crear'}: {e}"[:500]
            self.estado.guardar()
            return self.tg.enviar(p["chat"], f"❌ Ensayo: falló al {'editar' if editar else 'crear'} la guía de "
                                  f"prueba: {e}", p["msg"])
        p["estado"], p["guia_id"] = "ensayo", gid
        self.estado.guardar()
        que = "Se EDITÓ la guía de prueba" if editar else "Se CREÓ la guía de prueba"
        self.tg.enviar(p["chat"], f"🧪 ENSAYO – {que} (movimiento diferido {self.diferido_min} min, a las "
                       f"{g['horaMovimiento']})\n{texto}\n{self.sistema.link(gid)}", p["msg"])
