"""Cliente mínimo de la Bot API de Telegram."""
import json
import urllib.error
import urllib.request
import uuid


class Telegram:
    def __init__(self, token):
        self._base = f"https://api.telegram.org/bot{token}/"

    def _llamar(self, metodo, espera_http=30, **datos):
        req = urllib.request.Request(
            self._base + metodo,
            data=json.dumps({k: v for k, v in datos.items() if v is not None}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=espera_http) as r:
                return json.loads(r.read())["result"]
        except urllib.error.HTTPError as e:
            # El token va en la URL: no se incluye en el error.
            raise RuntimeError(f"Telegram {metodo}: HTTP {e.code} {e.read()[:200]!r}") from None

    def novedades(self, offset, espera=0):
        return self._llamar("getUpdates", espera_http=espera + 15, offset=offset, timeout=espera,
                            allowed_updates=["message", "callback_query"])

    def enviar(self, chat_id, texto, responder_a=None, botones=None):
        markup = None
        if botones:
            markup = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in fila] for fila in botones]}
        return self._llamar("sendMessage", chat_id=chat_id, text=texto,
                            reply_to_message_id=responder_a, reply_markup=markup,
                            allow_sending_without_reply=True, disable_web_page_preview=True)

    def enviar_documento(self, chat_id, url, titulo=None, responder_a=None):
        """Manda el PDF de la guía como archivo (guia-<ID>.pdf). Primero lo baja y lo sube; si eso falla,
        le pasa la URL a Telegram. Si todo falla, el link ya se mandó en el resumen: no se corta nada."""
        nombre = "guia-" + url.rstrip("/").rsplit("/", 1)[-1] + ".pdf"
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                pdf = r.read()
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
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())["result"]
        except (OSError, ValueError, KeyError):
            pass
        try:
            return self._llamar("sendDocument", espera_http=60, chat_id=chat_id, document=url, caption=titulo,
                                reply_to_message_id=responder_a, allow_sending_without_reply=True)
        except RuntimeError:
            return None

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
        """Solo apaga el relojito del botón. Telegram lo acepta unos segundos después del toque; como el bot
        lee cada 15 min, casi siempre está vencido. Eso no puede frenar lo que el botón tiene que hacer."""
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
