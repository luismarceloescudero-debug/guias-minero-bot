"""Cliente de la API de transporteminero.mendoza.gov.ar (la misma que usa la web)."""
import base64
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

URL = "https://transporteminero.mendoza.gov.ar"


class ErrorSistema(Exception):
    """caido=True: la página de Minería no responde (5xx, sin conexión, tarda demasiado). Eso se arregla
    solo cuando ellos la levantan, así que el bot reintenta. caido=False: otra cosa (clave mal, guía
    rechazada) que alguien tiene que mirar."""

    def __init__(self, texto, caido=False):
        super().__init__(texto)
        self.caido = caido


def _detalle(cuerpo):
    """Lo que dice el error, en una línea legible: si es una página HTML, solo su título (el 01/12 llegó
    una página entera con una imagen en base64 al Telegram de Marcelo)."""
    texto = cuerpo.decode(errors="replace")
    if "<html" in texto.lower() or "<!doctype" in texto.lower():
        t = re.search(r"<title[^>]*>(.*?)</title>", texto, re.I | re.S)
        return f"«{html.unescape(t.group(1)).strip()}»" if t else ""
    return texto[:200].strip()


class Sistema:
    def __init__(self, email, password, url=URL):
        self.url = url
        self._email, self._password = email, password
        self.token = None
        self.usuario = {}

    pausas = (3, 8)  # segundos entre reintentos cuando la página no responde

    def _pedir(self, metodo, ruta, datos=None, params=None):
        """Las consultas y el login se reintentan solos si la página de Minería está caída un rato.
        Crear una guía (POST /guia) NUNCA: un 503 a mitad de camino puede haberla guardado igual."""
        reintenta = metodo == "GET" or ruta == "/login"
        for i, pausa in enumerate((0,) + (self.pausas if reintenta else ())):
            if pausa:
                time.sleep(pausa)
            try:
                return self._pedir_una_vez(metodo, ruta, datos, params)
            except ErrorSistema as e:
                if not e.caido or i == len(self.pausas) or not reintenta:
                    raise

    def _pedir_una_vez(self, metodo, ruta, datos=None, params=None):
        url = self.url + ruta + ("?" + urllib.parse.urlencode(params) if params else "")
        cuerpo = json.dumps(datos).encode() if datos is not None else None
        req = urllib.request.Request(url, data=cuerpo, method=metodo)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "Mozilla/5.0 (guias-minero-bot)")
        if self.token:
            req.add_header("x-access-token", self.token)
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            detalle = _detalle(e.read()[:4000])
            if e.code >= 500:
                raise ErrorSistema(f"la página de Minería no responde ({metodo} {ruta}: HTTP {e.code} {detalle})".replace(" )", ")"),
                                   caido=True) from None
            raise ErrorSistema(f"{metodo} {ruta}: HTTP {e.code} {detalle}".strip()) from None
        except urllib.error.URLError as e:
            raise ErrorSistema(f"la página de Minería no responde ({metodo} {ruta}: sin conexión, {e.reason})",
                               caido=True) from None
        except (TimeoutError, ConnectionError) as e:  # tardó demasiado o cortó a mitad de la respuesta
            raise ErrorSistema(f"la página de Minería no responde ({metodo} {ruta}: {type(e).__name__})",
                               caido=True) from None

    def version(self):
        """Endpoint público: sirve para probar si el sitio responde desde este servidor."""
        return self._pedir("GET", "/version")

    def login(self):
        r = self._pedir("POST", "/login", {"email": self._email, "password": self._password})
        if not r or not r.get("token"):
            raise ErrorSistema("Login rechazado (revisar usuario y clave en los secretos).")
        self.token = r["token"]
        self.usuario = _payload_jwt(self.token)
        if self.usuario.get("estado") != 1:
            raise ErrorSistema("El usuario del sistema no está activo.")
        return self.usuario

    def guias(self, n=200):
        """Las últimas n guías del concesionario. Igual que el listado de la web: el servidor responde
        HTTP 500 si falta cualquiera de los campos del filtro, aunque vayan vacíos."""
        params = {"concesionario": self.usuario["_id"], "mineral": "", "patente": "", "numeroGuia": "",
                  "fecha1": "", "fecha2": "", "fecha3": "", "fecha4": "", "n": n}
        try:
            r = self._pedir("GET", "/guia", params=params)
        except ErrorSistema:
            if n == 50:
                raise
            params["n"] = 50  # el valor por defecto de la web
            r = self._pedir("GET", "/guia", params=params)
        return r if isinstance(r, list) else (r or {}).get("guias", [])

    def camiones(self):
        r = self._pedir("GET", "/camion")
        return r if isinstance(r, list) else (r or {}).get("camiones", [])

    def cargas(self):
        return self._pedir("GET", "/config/cargas") or []

    def crear(self, guia):
        r = self._pedir("POST", "/guia", {"guia": guia, "autor": self.usuario["_id"]})
        if not r or not r.get("_id"):
            raise ErrorSistema(f"El sistema no devolvió el ID de la guía: {r}")
        return r["_id"]

    def guia(self, guia_id):
        return self._pedir("GET", f"/guia/{guia_id}")

    def actualizar(self, guia):
        """Edita una guía existente (la web lo permite mientras está vigente: hasta 5 h después del movimiento)."""
        return self._pedir("PUT", f"/guia/{guia['_id']}", {"guia": guia, "autor": self.usuario["_id"]})

    def link(self, guia_id):
        return f"{self.url}/guiadownload/{guia_id}"


def _payload_jwt(token):
    parte = token.split(".")[1]
    parte += "=" * (-len(parte) % 4)
    return json.loads(base64.urlsafe_b64decode(parte))
