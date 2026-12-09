"""Aviso de cada guía emitida a la app de equipos HSV (Fase 3).

Un solo pedido `POST {APP_URL}/api/guia` con la clave compartida en el encabezado `X-Clave-Guias`. Es de mejor esfuerzo:
la guía ya salió en el sistema oficial, así que si la app no responde el bot sigue como si nada (nunca levanta una excepción).
Solo avisa; no cruza ni decide nada. Variables (GitHub Secrets o .env): APP_URL y APP_CLAVE; sin las dos no avisa.
"""
import json
import urllib.request

TIEMPO_MAXIMO = 8  # segundos: el aviso nunca debe demorar la emisión


class AvisoApp:
    def __init__(self, url, clave):
        self.url, self._clave = url.rstrip("/"), clave
        self.ultimo_error = ""

    def avisar(self, datos):
        """Si la app lo recibió, su respuesta ({"ok": true, "repetida": bool}; repetida = ya la tenía). Cualquier falla
        devuelve False y deja el motivo (sin la clave) en `ultimo_error`."""
        try:
            req = urllib.request.Request(
                self.url + "/api/guia", data=json.dumps(datos, ensure_ascii=False).encode("utf-8"), method="POST",
                # User-Agent propio: Cloudflare corta "Python-urllib/3.x" con 403 (error 1010) antes de llegar a la app.
                headers={"Content-Type": "application/json", "X-Clave-Guias": self._clave,
                         "User-Agent": "guias-minero-bot"})
            with urllib.request.urlopen(req, timeout=TIEMPO_MAXIMO) as r:
                if not 200 <= r.status < 300:
                    self.ultimo_error = f"HTTP {r.status}"
                    return False
                try:
                    respuesta = json.loads(r.read() or b"{}")
                except ValueError:
                    respuesta = {}
                return dict(respuesta, ok=True) if isinstance(respuesta, dict) else {"ok": True}
        except Exception as e:  # noqa: BLE001 - el aviso jamás puede romper una emisión
            self.ultimo_error = f"{type(e).__name__}: {e}".replace(self._clave, "***")
            return False


def desde_entorno(env):
    """La app a la que se avisa, o None si falta APP_URL o APP_CLAVE."""
    # strip("\ufeff"): un secreto pegado desde Windows puede traer BOM y la URL deja de ser "https" (07/12/2026)
    url, clave = ((env.get(k) or "").strip().strip("\ufeff").strip() for k in ("APP_URL", "APP_CLAVE"))
    return AvisoApp(url, clave) if url and clave else None
