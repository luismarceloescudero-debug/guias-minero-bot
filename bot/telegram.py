"""Cliente mínimo de la Bot API de Telegram."""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid


class Telegram:
    def __init__(self, token, cola=None):
        self._base = f"https://api.telegram.org/bot{token}/"
        # (url, clave) del Worker de Cloudflare: con el webhook puesto, Telegram le manda los mensajes al
        # Worker al instante y el bot los lee de su cola (GET /cola), que funciona igual que getUpdates.
        self.cola = cola

    def _de_la_cola(self, offset, espera):
        url, clave = self.cola
        req = urllib.request.Request(f"{url.rstrip('/')}/cola?offset={offset}&espera={espera}",
                                     headers={"Authorization": f"Bearer {clave}",
                                              "User-Agent": "guias-minero-bot"})
        try:
            with urllib.request.urlopen(req, timeout=espera + 15) as r:
                return json.loads(r.read())["result"]
        except urllib.error.HTTPError as e:  # la clave no va en el error
            raise RuntimeError(f"Cola del Worker: HTTP {e.code} {e.read()[:200]!r}") from None

    def _llamar(self, metodo, espera_http=30, intentos=3, **datos):
        """Si la red corta (Connection reset, timeout) reintenta: el 09/12 un corte al mandar "✅ Guía emitida"
        dejó al chofer sin aviso ni PDF. Un error HTTP (Telegram contestó) no se reintenta. Si el corte fue
        después de que Telegram lo recibió, puede llegar repetido: mejor eso que perderlo."""
        req = urllib.request.Request(
            self._base + metodo,
            data=json.dumps({k: v for k, v in datos.items() if v is not None}).encode(),
            headers={"Content-Type": "application/json"},
        )
        for intento in range(1, intentos + 1):
            try:
                with urllib.request.urlopen(req, timeout=espera_http) as r:
                    return json.loads(r.read())["result"]
            except urllib.error.HTTPError as e:
                # El token va en la URL: no se incluye en el error.
                raise RuntimeError(f"Telegram {metodo}: HTTP {e.code} {e.read()[:200]!r}") from None
            except OSError as e:  # URLError, ConnectionResetError y TimeoutError son OSError
                if intento == intentos:
                    raise
                print(f"Telegram {metodo}: corte de red ({type(e).__name__}: {e}); reintento {intento}",
                      file=sys.stderr)
                time.sleep(2 * intento)

    def novedades(self, offset, espera=0, intentos=3):
        """getUpdates se puede repetir sin riesgo: el offset evita duplicados. Si la red corta
        (Connection reset, timeout), reintenta en vez de tumbar la corrida (visto el 10/11)."""
        for intento in range(1, intentos + 1):
            try:
                if self.cola:
                    return self._de_la_cola(offset, espera)
                return self._llamar("getUpdates", espera_http=espera + 15, intentos=1, offset=offset, timeout=espera,
                                    allowed_updates=["message", "callback_query"])
            except (urllib.error.URLError, OSError):
                if intento == intentos:
                    raise
                time.sleep(2 * intento)

    def enviar(self, chat_id, texto, responder_a=None, botones=None):
        markup = None
        if botones:
            # Un dato que empieza con https:// es un botón que abre ese link (ej. compartir una invitación)
            markup = {"inline_keyboard": [[{"text": t, ("url" if d.startswith("https://") else "callback_data"): d}
                                           for t, d in fila] for fila in botones]}
        return self._llamar("sendMessage", chat_id=chat_id, text=texto,
                            reply_to_message_id=responder_a, reply_markup=markup,
                            allow_sending_without_reply=True, disable_web_page_preview=True)

    def yo(self):
        """Los datos del propio bot (su @usuario arma los links de invitación)."""
        return self._llamar("getMe")

    def enviar_foto(self, chat_id, url, titulo=None):
        """Manda una foto que Telegram baja de la URL (el QR del bot)."""
        return self._llamar("sendPhoto", chat_id=chat_id, photo=url, caption=titulo)

    def bajar_pdf(self, url, intentos=3, pausa=5):
        """Baja el PDF de la guía. Apenas creada, el sistema puede tardar en generarlo: reintenta."""
        motivo = ""
        for i in range(intentos):
            if i:
                time.sleep(pausa)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (guias-minero-bot)",
                                                           "Accept": "application/pdf"})
                with urllib.request.urlopen(req, timeout=60) as r:  # urllib sigue las redirecciones solo
                    pdf, tipo = r.read(), r.headers.get("Content-Type", "")
                if pdf.startswith(b"%PDF"):
                    return pdf
                motivo = f"no vino un PDF ({tipo or 'sin tipo'}, {len(pdf)} bytes: {pdf[:60]!r})"
            except urllib.error.HTTPError as e:
                motivo = f"HTTP {e.code} al bajarlo"
            except (OSError, ValueError) as e:
                motivo = f"{type(e).__name__} al bajarlo: {e}"
            print(f"PDF {url} intento {i + 1}: {motivo}", file=sys.stderr)
        raise RuntimeError(motivo)

    def enviar_documento(self, chat_id, url, titulo=None, responder_a=None):
        """Manda el PDF de la guía como archivo (guia-<ID>.pdf). Primero lo baja y lo sube; si eso falla,
        le pasa la URL a Telegram. Si los dos fallan, RuntimeError con los dos motivos (el link ya se
        mandó en el resumen; quien llama avisa al admin)."""
        nombre = "guia-" + url.rstrip("/").rsplit("/", 1)[-1] + ".pdf"
        try:
            pdf = self.bajar_pdf(url)
            campos = {"chat_id": str(chat_id), "caption": titulo or "", "allow_sending_without_reply": "true"}
            if responder_a:
                campos["reply_to_message_id"] = str(responder_a)
            limite = uuid.uuid4().hex
            partes = [f'--{limite}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                      for k, v in campos.items()]
            partes.append(f'--{limite}\r\nContent-Disposition: form-data; name="document"; filename="{nombre}"\r\n'
                          "Content-Type: application/pdf\r\n\r\n".encode() + pdf + b"\r\n")
            cuerpo = b"".join(partes) + f"--{limite}--\r\n".encode()
            req = urllib.request.Request(self._base + "sendDocument", data=cuerpo,
                                         headers={"Content-Type": f"multipart/form-data; boundary={limite}"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read())["result"]
            except urllib.error.HTTPError as e:  # el token va en la URL: no se incluye
                raise RuntimeError(f"Telegram sendDocument: HTTP {e.code} {e.read()[:200]!r}") from None
        except (RuntimeError, OSError, ValueError, KeyError) as e:
            subida = f"subir el archivo: {e}"
            print(f"PDF {nombre}: falló {subida}", file=sys.stderr)
        try:
            return self._llamar("sendDocument", espera_http=60, chat_id=chat_id, document=url, caption=titulo,
                                reply_to_message_id=responder_a, allow_sending_without_reply=True)
        except (RuntimeError, OSError) as e:
            por_link = f"pasarle el link a Telegram: {e}"
            print(f"PDF {nombre}: falló {por_link}", file=sys.stderr)
        raise RuntimeError(f"no pude {subida}; ni {por_link}")

    def comandos(self, scope, lista):
        """Carga el menú de comandos (el botón «Menú» de Telegram). scope: {"type": "default"} o
        {"type": "chat", "chat_id": ...}; lista: [(comando, descripción)]."""
        return self._llamar("setMyCommands", scope=scope,
                            commands=[{"command": c, "description": d} for c, d in lista])

    def copiar(self, desde_chat, message_id, chat_id, responder_a=None):
        """Reenvía un mensaje (texto, PDF o foto) sin el cartel de 'reenviado'."""
        return self._llamar("copyMessage", chat_id=chat_id, from_chat_id=desde_chat, message_id=message_id,
                            reply_to_message_id=responder_a, allow_sending_without_reply=True)

    def responder_boton(self, callback_id, texto=None):
        """Solo apaga el relojito del botón. Telegram lo acepta unos segundos después del toque y una sola
        vez: con el webhook ya lo contestó el Worker ("⏳ Recibido"). Eso no puede frenar lo que el botón
        tiene que hacer."""
        try:
            return self._llamar("answerCallbackQuery", callback_query_id=callback_id, text=texto)
        except RuntimeError:
            return None

    def quitar_botones(self, chat_id, message_id):
        try:
            self._llamar("editMessageReplyMarkup", chat_id=chat_id, message_id=message_id,
                         reply_markup={"inline_keyboard": []})
        except RuntimeError:
            pass  # el mensaje ya no tiene botones

    def poner_botones(self, chat_id, message_id, markup):
        """Devuelve los botones originales que el Worker había cambiado por "⏳ En proceso"."""
        try:
            self._llamar("editMessageReplyMarkup", chat_id=chat_id, message_id=message_id, reply_markup=markup)
        except RuntimeError:
            pass
