"""Interpreta pedidos informales de choferes ("guía de ripiera a godoy cruz TR21 BA15")."""
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

RUTA_FLOTA = Path(__file__).resolve().parent.parent / "datos" / "flota.json"
RE_PATENTE = re.compile(r"^(?:[A-Z]{3}[0-9]{3}|[A-Z]{2}[0-9]{3}[A-Z]{2})$")


def normalizar(texto):
    """Minúsculas, sin tildes ni signos, espacios simples."""
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[^a-z0-9ñ ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def cargar_flota(ruta=None):
    """La flota real tiene DNIs: viene del secreto FLOTA_JSON o de datos/flota.json (fuera de git)."""
    if ruta is None and os.environ.get("FLOTA_JSON", "").strip():
        return json.loads(os.environ["FLOTA_JSON"])
    with open(ruta or RUTA_FLOTA, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class Pedido:
    destino: str = None        # clave de lugares (ej. "san_martin")
    origen: str = None         # clave de lugares; None = por defecto del vehículo
    tractor: str = None        # interno (ej. "TR21")
    batea: str = None          # interno (ej. "BA15")
    sin_batea: bool = False    # VL11: volcador chico, sin batea
    cantera: str = None        # clave de canteras de terceros (ej. "frettes"): la guía la hace la cantera
    pide_guia: bool = False    # dice "guía": en un grupo solo se toma como pedido si lo dice
    chofer_dni: str = None     # chofer nombrado en el texto ("...WILLIAN", "Villegas", o su DNI)
    avisos: list = field(default_factory=list)

    @property
    def conjunto_explicito(self):
        return self.tractor is not None and (self.batea is not None or self.sin_batea)


def _interno(prefijo, numero):
    return f"{prefijo}{int(numero):02d}"


def interpretar(texto, flota):
    """Devuelve un Pedido, o None si el texto no parece un pedido de guía."""
    t = normalizar(texto)
    p = Pedido()

    p.pide_guia = bool(re.search(r"\bguia", t))
    for clave, cantera in (flota.get("canteras") or {}).items():
        if any(re.search(rf"\b{re.escape(normalizar(a))}\b", t) for a in cantera["alias"]):
            p.cantera = clave

    # Internos: "tr21", "tr 21", "tractor 21", "ba09", "batea 9", "vl11"
    for m in re.finditer(r"\b(tr|tractor)\s*(\d{1,2})\b", t):
        p.tractor = _interno("TR", m.group(2))
    for m in re.finditer(r"\b(vl)\s*(\d{1,2})\b", t):
        p.tractor = _interno("VL", m.group(2))
    for m in re.finditer(r"\b(ba|batea)\s*(\d{1,2})\b", t):
        p.batea = _interno("BA", m.group(2))

    # Patentes escritas directo (ej. "AD291BF")
    por_dominio_tr = {v["dominio"]: k for k, v in flota["tractores"].items()}
    por_dominio_ba = {v: k for k, v in flota["bateas"].items()}
    for palabra in t.upper().split():
        if palabra in por_dominio_tr and p.tractor is None:
            p.tractor = por_dominio_tr[palabra]
        elif palabra in por_dominio_ba and p.batea is None:
            p.batea = por_dominio_ba[palabra]
        elif palabra in flota.get("bateas_de_baja", []):
            p.avisos.append(f"La batea {palabra} está dada de baja.")

    if p.tractor and flota["tractores"].get(p.tractor, {}).get("sin_batea"):
        p.sin_batea = True

    # Lugares: el que sigue a "de/desde" es origen; a "a/hasta/para", destino.
    encontrados = []
    for clave, lugar in flota["lugares"].items():
        for alias in sorted(lugar["alias"], key=len, reverse=True):
            for m in re.finditer(rf"\b{re.escape(alias)}\b", t):
                encontrados.append((m.start(), m.end(), clave))
    encontrados.sort()
    usados = []
    for ini, fin, clave in encontrados:
        if any(ini < f and fin > i for i, f, _ in usados):
            continue  # "lujan de cuyo" ya cubre "lujan"
        usados.append((ini, fin, clave))
        previa = t[:ini].split()[-1:] or [""]
        if previa[0] in ("de", "desde", "del"):
            p.origen = clave
        else:
            p.destino = clave

    p.chofer_dni, ambiguo = chofer_mencionado(texto, flota)
    if ambiguo:
        p.avisos.append("El nombre del chofer coincide con más de uno de la lista.")
    es_pedido = p.pide_guia or p.destino or p.tractor or p.cantera
    return p if es_pedido else None


PALABRAS_GENERICAS = {"sociedad", "anonima", "responsabilidad", "limitada", "hnos", "hermanos", "cantera",
                      "canteras", "ripiera", "aridos", "mendoza", "srl", "sas", "sa", "sh", "sociedades", "comercial",
                      "industrial", "minera", "construcciones", "servicios"}


def leer_identificacion(texto):
    """'/alta 30-71234567-1 FRETTES S.A.' → ('30712345671', 'FRETTES S.A.'). El número va primero."""
    m = re.match(r"\s*([\d][\d .\-]*\d|\d)\s*(.*)$", texto or "", re.S)
    if not m:
        return "", (texto or "").strip()
    return re.sub(r"\D", "", m.group(1)), m.group(2).strip()


def cuit_valido(numero):
    """Dígito verificador de CUIT/CUIL (módulo 11)."""
    if not re.fullmatch(r"\d{11}", numero or ""):
        return False
    pesos = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    resto = sum(int(d) * p for d, p in zip(numero, pesos)) % 11
    dv = {0: 0, 1: 9}.get(resto, 11 - resto)
    return dv == int(numero[10])


def formatear_cuit(numero):
    return f"{numero[:2]}-{numero[2:10]}-{numero[10:]}"


def alias_de_razon_social(razon_social):
    """Palabras con que un chofer nombraría a la cantera ('FRETTES S.A.' → ['frettes'])."""
    return [w for w in normalizar(razon_social).split() if len(w) >= 4 and w not in PALABRAS_GENERICAS]


def chofer_mencionado(texto, flota):
    """(dni, ambiguo): el chofer que nombra el texto por DNI, nombre o apellido, si es uno solo."""
    t = normalizar(texto)
    for m in re.finditer(r"\b\d{7,8}\b", t):
        c = chofer_por_dni(flota, m.group(0))
        if c:
            return c["dni"], False
    de_lugares = {w for lugar in flota["lugares"].values() for a in lugar["alias"] for w in normalizar(a).split()}
    palabras = set(t.split())
    encontrados = [c["dni"] for c in flota["choferes"]
                   if any(w in palabras for w in normalizar(c["nombre"]).split() if len(w) >= 4 and w not in de_lugares)]
    if len(encontrados) == 1:
        return encontrados[0], False
    return None, len(encontrados) > 1


def dueño_habitual(flota, tractor):
    """El chofer que suele manejar ese tractor, si hay uno."""
    return next((c for c in flota["choferes"] if (c.get("habitual") or [None])[0] == tractor), None)


def chofer_por_dni(flota, dni):
    dni = re.sub(r"\D", "", str(dni))
    return next((c for c in flota["choferes"] if c["dni"] == dni), None)


def pesos(flota, ejes):
    regla = flota["pesos_por_ejes"].get(str(ejes))
    if not regla:
        return None
    return {"tara": regla["tara"], "neto": regla["neto"], "bruto": regla["tara"] + regla["neto"]}
