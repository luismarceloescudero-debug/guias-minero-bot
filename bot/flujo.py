"""Flujo del bot: alta de choferes, pedidos, confirmación del conjunto y emisión."""
import json
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import guia as G
from .pedidos import Pedido, chofer_por_dni, interpretar
from .sistema import ErrorSistema

ESPERANDO = ("confirmar_conjunto", "esperando_conjunto", "esperando_destino", "consultar_admin")


def hoy_art():
    return datetime.now(G.ART).strftime("%Y-%m-%d")


class Estado:
    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self.d = {"offset": 0, "pausa": False, "choferes": {}, "altas": {}, "pedidos": {},
                  "emitidas": {"fecha": "", "n": 0}}
        if self.ruta.exists():
            self.d.update(json.loads(self.ruta.read_text(encoding="utf-8")))

    def guardar(self):
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.ruta)

    def emitidas_hoy(self):
        e = self.d["emitidas"]
        return e["n"] if e["fecha"] == hoy_art() else 0

    def sumar_emitida(self):
        n = self.emitidas_hoy() + 1
        self.d["emitidas"] = {"fecha": hoy_art(), "n": n}


class Bot:
    def __init__(self, tg, sistema, flota, estado, admin_id, emitir=False, max_dia=15):
        self.tg, self.sistema, self.flota, self.estado = tg, sistema, flota, estado
        self.admin = int(admin_id)
        self.emitir = emitir
        self.max_dia = max_dia

    # ---------- entrada ----------

    def procesar(self, update):
        if "callback_query" in update:
            self._boton(update["callback_query"])
        elif "message" in update:
            m = update["message"]
            if self._frettes_id() == m["from"]["id"] and not (m.get("text") or "").startswith("/"):
                return self._de_frettes(m)
            if m.get("text"):
                self._mensaje(m)

    def revisar_colgados(self):
        """Pedidos que quedaron 'emitiendo' (la corrida se cortó en el POST) o vencidos."""
        for clave, p in self.estado.d["pedidos"].items():
            if p["estado"] == "emitiendo":
                p["estado"] = "revisar"
                self.tg.enviar(self.admin, f"⚠️ El pedido de {p['nombre']} ({p['texto']!r}) se cortó "
                               "mientras se guardaba. Fijate en el sistema si la guía se creó; no lo reintento.")
            elif p["estado"] in ESPERANDO + ("frettes",) and p["creado"][:10] < hoy_art():
                p["estado"] = "vencido"
        self.estado.guardar()

    # ---------- mensajes ----------

    def _mensaje(self, m):
        uid, chat, texto = m["from"]["id"], m["chat"]["id"], m["text"].strip()
        if m["chat"].get("type") != "private":
            return  # solo chats privados con el bot
        if texto.startswith("/"):
            return self._comando(uid, chat, texto, m)
        if uid == self.admin:
            return self.tg.enviar(chat, "Hola Marcelo. Comandos: /estado /pausa /seguir /prueba")
        dni = self.estado.d["choferes"].get(str(uid))
        if not dni:
            return self.tg.enviar(chat, "Todavía no estás dado de alta. Mandá /alta y tu DNI, ej: /alta 12345678")
        chofer = chofer_por_dni(self.flota, dni)

        abierto = self._pedido_abierto(uid)
        if abierto and abierto["estado"] in ("esperando_conjunto", "esperando_destino", "confirmar_conjunto"):
            extra = interpretar(texto, self.flota) or Pedido()
            if extra.tractor:
                abierto["tractor"], abierto["batea"] = extra.tractor, extra.batea
            if extra.destino:
                abierto["destino"] = extra.destino
            if extra.origen:
                abierto["origen"] = extra.origen
            if extra.tractor or extra.destino or extra.origen:
                abierto["confirmado"] = bool(extra.tractor) or abierto.get("confirmado", False)
                return self._avanzar(abierto, chofer)

        pedido = interpretar(texto, self.flota)
        if pedido is None:
            return self.tg.enviar(chat, "No entendí el pedido. Ejemplo: guía a San Martín TR21 BA15", m["message_id"])
        if abierto:
            abierto["estado"] = "reemplazado"
        clave = f"{chat}:{m['message_id']}"
        p = {"clave": clave, "chat": chat, "msg": m["message_id"], "uid": uid, "dni": dni,
             "nombre": chofer["nombre"], "texto": texto, "creado": datetime.now(G.ART).isoformat(),
             "destino": pedido.destino, "origen": pedido.origen, "tractor": pedido.tractor,
             "batea": pedido.batea, "frettes": pedido.frettes, "avisos": pedido.avisos,
             "confirmado": pedido.conjunto_explicito, "estado": "nuevo"}
        self.estado.d["pedidos"][clave] = p
        self._avanzar(p, chofer)

    def _comando(self, uid, chat, texto, m):
        cmd, _, arg = texto.partition(" ")
        cmd = cmd.split("@")[0].lower()
        if cmd == "/start":
            return self.tg.enviar(chat, "Hola! Soy el bot de guías de Hormiserv. Para empezar mandá "
                                  "/alta y tu DNI. Después pedí la guía así: guía a San Martín TR21 BA15")
        if cmd == "/id":
            return self.tg.enviar(chat, f"Tu ID de Telegram es {uid}")
        if cmd == "/alta":
            chofer = chofer_por_dni(self.flota, arg)
            if not chofer:
                return self.tg.enviar(chat, "Ese DNI no está en la lista de choferes. Avisale a Marcelo.")
            if self.estado.d["choferes"].get(str(uid)) == chofer["dni"]:
                return self.tg.enviar(chat, f"Ya estás dado de alta, {chofer['nombre'].title()}.")
            usuario = m["from"].get("username") or m["from"].get("first_name", "")
            self.estado.d["altas"][str(uid)] = {"dni": chofer["dni"], "chat": chat}
            self.tg.enviar(self.admin, f"Alta pedida: {chofer['nombre']} (DNI {chofer['dni']}) desde "
                           f"la cuenta de Telegram «{usuario}». ¿La apruebo?",
                           botones=[[("✅ Aprobar", f"alta_ok:{uid}"), ("❌ Rechazar", f"alta_no:{uid}")]])
            return self.tg.enviar(chat, "Listo, Marcelo tiene que aprobar tu alta. Te aviso.")
        if uid != self.admin:
            return self.tg.enviar(chat, "Comando no disponible.")
        if cmd == "/pausa":
            self.estado.d["pausa"] = True
            return self.tg.enviar(chat, "⏸ Emisión automática en pausa: todo pedido te lo consulto.")
        if cmd == "/seguir":
            self.estado.d["pausa"] = False
            return self.tg.enviar(chat, "▶️ Emisión automática activa.")
        if cmd == "/estado":
            abiertos = [p for p in self.estado.d["pedidos"].values() if p["estado"] in ESPERANDO]
            lineas = [f"Modo: {'EMITE' if self.emitir else 'PRUEBA (no guarda guías)'}"
                      f"{' · EN PAUSA' if self.estado.d['pausa'] else ''}",
                      f"Emitidas hoy: {self.estado.emitidas_hoy()} de {self.max_dia}",
                      f"Choferes dados de alta: {len(self.estado.d['choferes'])}",
                      f"Pedidos pendientes: {len(abiertos)}"]
            lineas += [f"• {p['nombre']}: {p['texto']!r} ({p['estado']})" for p in abiertos]
            return self.tg.enviar(chat, "\n".join(lineas))
        if cmd == "/prueba":
            try:
                v = self.sistema.version()
                self.sistema.login()
                n = len(self.sistema.guias(dias=7))
                return self.tg.enviar(chat, f"✅ Sistema OK (versión {v}). Login OK. Guías últimos 7 días: {n}")
            except ErrorSistema as e:
                return self.tg.enviar(chat, f"❌ {e}")
        return self.tg.enviar(chat, "Comandos: /estado /pausa /seguir /prueba")

    # ---------- botones ----------

    def _boton(self, q):
        uid, datos = q["from"]["id"], q.get("data", "")
        accion, _, clave = datos.partition(":")
        msg = q.get("message") or {}
        self.tg.responder_boton(q["id"])
        if msg:
            self.tg.quitar_botones(msg["chat"]["id"], msg["message_id"])

        if accion in ("alta_ok", "alta_no") and uid == self.admin:
            alta = self.estado.d["altas"].pop(clave, None)
            if not alta:
                return
            if accion == "alta_ok":
                self.estado.d["choferes"][clave] = alta["dni"]
                nombre = chofer_por_dni(self.flota, alta["dni"])["nombre"].title()
                self.tg.enviar(alta["chat"], f"✅ Listo {nombre}, ya podés pedir guías. Ej: guía a San Martín TR21 BA15")
                return self.tg.enviar(self.admin, f"Alta aprobada: {nombre}.")
            self.tg.enviar(alta["chat"], "Tu alta no fue aprobada. Hablá con Marcelo.")
            return self.tg.enviar(self.admin, "Alta rechazada.")

        p = self.estado.d["pedidos"].get(clave)
        if not p:
            return
        chofer = chofer_por_dni(self.flota, p["dni"])
        if accion in ("si", "otro") and uid == p["uid"] and p["estado"] == "confirmar_conjunto":
            if accion == "si":
                p["confirmado"] = True
                return self._avanzar(p, chofer)
            p["tractor"] = p["batea"] = None
            p["estado"] = "esperando_conjunto"
            return self.tg.enviar(p["chat"], "Dale. ¿Con qué tractor y batea vas? Respondé ej: TR21 BA15")
        if accion in ("emitir", "cancelar") and uid == self.admin and p["estado"] == "consultar_admin":
            if accion == "emitir":
                return self._emitir(p, chofer, aprobado=True)
            p["estado"] = "cancelado"
            self.tg.enviar(self.admin, "Pedido cancelado.")
            return self.tg.enviar(p["chat"], "Marcelo revisó tu pedido: esta guía no sale por el bot. Hablá con él.",
                                  p["msg"])

    # ---------- lógica del pedido ----------

    def _pedido_abierto(self, uid):
        abiertos = [p for p in self.estado.d["pedidos"].values() if p["uid"] == uid and p["estado"] in ESPERANDO]
        return max(abiertos, key=lambda p: p["creado"]) if abiertos else None

    def _lugar(self, clave):
        return self.flota["lugares"][clave]["nombre"]

    def _conjunto(self, p):
        tr = self.flota["tractores"].get(p["tractor"] or "")
        if not tr:
            return None
        sin_batea = tr.get("sin_batea", False)
        ba = None if sin_batea else self.flota["bateas"].get(p["batea"] or "")
        if not sin_batea and not ba:
            return None
        return {"tractor": p["tractor"], "tractor_dominio": tr["dominio"], "ejes": tr["ejes"],
                "batea": None if sin_batea else p["batea"], "batea_dominio": ba, "origen_defecto": tr["origen"]}

    def _avanzar(self, p, chofer):
        chat, msg = p["chat"], p["msg"]
        nombre = chofer["nombre"].split()[0].title()

        if not p["destino"]:
            p["estado"] = "esperando_destino"
            return self.tg.enviar(chat, f"Hola {nombre}! ¿A qué destino vas? (San Martín, Tunuyán, Godoy Cruz, San Juan…)", msg)

        if not p["confirmado"]:
            habitual = chofer.get("habitual")
            if habitual and not p["tractor"]:
                p["tractor"], p["batea"] = habitual[0], (habitual[1] if len(habitual) > 1 else None)
            c = self._conjunto(p)
            if c:
                origen = ("la cantera de Frettes" if p["frettes"]
                          else self._lugar(p["origen"] or c["origen_defecto"]))
                con =f"{c['tractor']} con {c['batea']}" if c["batea"] else c["tractor"]
                p["estado"] = "confirmar_conjunto"
                return self.tg.enviar(chat, f"Hola {nombre}! ¿Confirmás {con}, de {origen} a {self._lugar(p['destino'])}?",
                                      msg, botones=[[("✅ Sí", f"si:{p['clave']}"), ("✏️ Otro", f"otro:{p['clave']}")]])
            p["estado"] = "esperando_conjunto"
            return self.tg.enviar(chat, f"Hola {nombre}! ¿Con qué tractor y batea vas? Respondé ej: TR21 BA15", msg)

        c = self._conjunto(p)
        if not c:
            p["estado"] = "esperando_conjunto"
            return self.tg.enviar(chat, f"No encuentro el conjunto {p['tractor'] or '?'} / {p['batea'] or '?'} en la "
                                  "lista de la flota. Mandame el tractor y la batea, ej: TR21 BA15", msg)
        if p["frettes"]:
            return self._pedir_a_frettes(p, chofer, c)
        return self._emitir(p, chofer)

    # ---------- Frettes: la guía la hace Frettes, el bot se la pide ----------

    def _frettes_id(self):
        valor = (self.flota.get("frettes") or {}).get("telegram_id")
        return int(valor) if valor else None

    def _pedir_a_frettes(self, p, chofer, c):
        """Arma el pedido en el formato de siempre y se lo manda a Frettes (Telegram y/o link de WhatsApp)."""
        p["estado"] = "frettes"
        linea = " - ".join([c["tractor_dominio"], c["batea_dominio"] or "SIN BATEA", f"{c['ejes']} EJES",
                            chofer["nombre"].upper(), chofer["dni"], self._lugar(p["destino"]).upper()])
        texto = f"Hola, buen día! Somos Hormiserv. Necesitamos guía para retirar de su cantera:\n{linea}\nGracias!"
        cfg = self.flota.get("frettes") or {}
        por_telegram = False
        if self._frettes_id():
            try:
                enviado = self.tg.enviar(self._frettes_id(), texto + "\n\n(Respondé a este mensaje con la guía "
                                         "y se la paso al chofer.)")
                p["frettes_msg"] = (enviado or {}).get("message_id")
                por_telegram = True
            except RuntimeError as e:
                self.tg.enviar(self.admin, f"⚠️ No pude escribirle a Frettes por Telegram: {e}")
        numero = "".join(ch for ch in str(cfg.get("whatsapp") or "") if ch.isdigit())
        whatsapp = f"https://wa.me/{numero}?text={urllib.parse.quote(texto)}" if numero else None

        if por_telegram:
            al_chofer = "Ya se la pedí a Frettes; te reenvío la guía cuando contesten."
        elif whatsapp:
            al_chofer = f"Tocá este link y mandale el mensaje a Frettes por WhatsApp (ya está escrito):\n{whatsapp}"
        else:
            al_chofer = "Le pasé los datos a Marcelo para que se la pida."
        self.tg.enviar(p["chat"], f"Es retiro de Frettes: la guía la hace Frettes. {al_chofer}", p["msg"])
        donde = ("Se lo mandé a Frettes por Telegram." if por_telegram
                 else "Frettes no está en Telegram: hay que mandárselo." if not whatsapp
                 else "Le pasé al chofer el link de WhatsApp.")
        extra = f"\nWhatsApp: {whatsapp}" if whatsapp else ""
        self.tg.enviar(self.admin, f"📋 Pedido de Frettes de {p['nombre']}\n{linea}\n{donde}{extra}")

    def _de_frettes(self, m):
        """Lo que manda Frettes (link, PDF o foto de la guía) se le reenvía al chofer del pedido."""
        abiertos = [p for p in self.estado.d["pedidos"].values() if p["estado"] == "frettes"]
        ref = (m.get("reply_to_message") or {}).get("message_id")
        p = next((x for x in abiertos if ref and x.get("frettes_msg") == ref), None)
        if p is None and len(abiertos) == 1:
            p = abiertos[0]
        if p is None:
            return self.tg.enviar(m["chat"]["id"], "Gracias! Para saber de qué chofer es, respondé (deslizá) "
                                  "sobre el mensaje del pedido." if abiertos else "No tengo pedidos pendientes para Frettes.")
        self.tg.copiar(m["chat"]["id"], m["message_id"], p["chat"], responder_a=p["msg"])
        self.tg.copiar(m["chat"]["id"], m["message_id"], self.admin)
        p["estado"] = "frettes_respondido"
        self.tg.enviar(m["chat"]["id"], f"Gracias! Se la pasé a {p['nombre'].title()}.")

    def _consultar(self, p, motivo, detalle=""):
        p["estado"] = "consultar_admin"
        self.tg.enviar(self.admin, f"❓ {motivo}\nPedido de {p['nombre']}: {p['texto']!r}\n\n{detalle}".strip(),
                       botones=[[("✅ Emitir", f"emitir:{p['clave']}"), ("❌ Cancelar", f"cancelar:{p['clave']}")]])
        return self.tg.enviar(p["chat"], "Recibido. Marcelo tiene que revisar este pedido, te aviso.", p["msg"])

    def _a_mano(self, p, motivo):
        p["estado"] = "a_mano"
        self.tg.enviar(self.admin, f"✋ No puedo emitir el pedido de {p['nombre']} ({p['texto']!r}): {motivo}\n"
                       "Hay que hacerla a mano en el sistema.")
        return self.tg.enviar(p["chat"], "Recibido. Esta guía la carga Marcelo, te aviso.", p["msg"])

    def _emitir(self, p, chofer, aprobado=False):
        c = self._conjunto(p)
        origen = p["origen"] or c["origen_defecto"]
        if origen == p["destino"]:
            return self._a_mano(p, "el origen y el destino son el mismo lugar.")
        try:
            self.sistema.login()
            guias = self.sistema.guias()
            cargas, camiones = self.sistema.cargas(), self.sistema.camiones()
        except ErrorSistema as e:
            p["estado"] = "consultar_admin"
            self.tg.enviar(self.admin, f"❌ Error con el sistema de guías: {e}\nEl pedido de {p['nombre']} queda pendiente.",
                           botones=[[("🔁 Reintentar", f"emitir:{p['clave']}"), ("❌ Cancelar", f"cancelar:{p['clave']}")]])
            return

        base, g_origen, g_destino = G.buscar_plantillas(guias, self.flota, c, origen, p["destino"])
        if not base or not g_origen:
            return self._a_mano(p, f"no hay guías anteriores desde {self._lugar(origen)} para copiar.")
        if not g_destino:
            return self._a_mano(p, f"nunca se emitió una guía a {self._lugar(p['destino'])}; la primera va a mano.")

        previa = G.ultima(guias, lambda g: g.get("dni") == chofer["dni"] and g.get("nombreApellido"))
        chofer = dict(chofer, nombre=previa["nombreApellido"] if previa else chofer["nombre"])
        g = G.armar(base, g_origen, g_destino, c, chofer, self.flota, cargas, camiones)
        errores = G.validar(g, self.flota, c, chofer)
        texto = G.resumen(g, c, self._lugar(origen), self._lugar(p["destino"]))
        if p["avisos"]:
            texto += "\n⚠️ " + " ".join(p["avisos"])
        if errores:
            return self._a_mano(p, "\n• " + "\n• ".join(errores) + "\n\n" + texto)

        if not aprobado:
            hace_30 = datetime.now(timezone.utc) - timedelta(minutes=30)
            reciente = G.ultima(guias, lambda x: x.get("dominio") == c["tractor_dominio"]
                                and (x.get("createdAt") or "") >= hace_30.isoformat()[:19])
            if reciente:
                return self._consultar(p, "Ya hay una guía de este tractor en los últimos 30 minutos.", texto)
            if self.estado.d["pausa"]:
                return self._consultar(p, "Emisión automática en pausa.", texto)
            if self.estado.emitidas_hoy() >= self.max_dia:
                return self._consultar(p, f"Se llegó al tope de {self.max_dia} guías automáticas por día.", texto)
            if p["avisos"]:
                return self._consultar(p, "El pedido trae algo raro.", texto)

        if not self.emitir:
            p["estado"] = "prueba"
            self.tg.enviar(self.admin, "🧪 MODO PRUEBA – esta guía NO se guardó:\n\n" + texto)
            return self.tg.enviar(p["chat"], "Recibido. (Bot en prueba: Marcelo carga la guía.)", p["msg"])

        p["estado"] = "emitiendo"
        self.estado.guardar()
        try:
            guia_id = self.sistema.crear(g)
        except ErrorSistema as e:
            p["estado"] = "revisar"
            self.estado.guardar()
            self.tg.enviar(self.admin, f"❌ Falló al guardar la guía de {p['nombre']}: {e}\n"
                           "Fijate en el sistema si se creó igual; no la reintento.")
            return self.tg.enviar(p["chat"], "Hubo un problema con el sistema. Marcelo lo revisa.", p["msg"])
        p["estado"], p["guia_id"] = "emitida", guia_id
        self.estado.sumar_emitida()
        self.estado.guardar()
        link = self.sistema.link(guia_id)
        self.tg.enviar(p["chat"], f"✅ Tu guía: {link}", p["msg"])
        self.tg.enviar(self.admin, f"✅ Guía emitida\n{texto}\n{link}")
