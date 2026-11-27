"""Interpreta pedidos informales de choferes ("guía de ripiera a godoy cruz TR21 BA15")."""
import copy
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
        # lstrip('﻿'): PowerShell puede agregar BOM (EF BB BF) al pipear a gh secret set
        return json.loads(os.environ["FLOTA_JSON"].lstrip("﻿"))
    with open(ruta or RUTA_FLOTA, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class Pedido:
    destino: str = None           # clave de lugares (ej. "san_martin")
    destino_libre_texto: str = None  # dirección libre mencionada con "DESTINO <texto>"
    origen_libre_texto: str = None   # origen libre mencionado con "ORIGEN <texto>"
    origen: str = None            # clave de lugares; None = por defecto del vehículo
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
    # Primero se queda con los nombres mas largos: "planta lujan" le gana a "planta" y a "lujan",
    # que son pedazos del mismo texto. Despues se leen de izquierda a derecha para saber cual es
    # el origen y cual el destino.
    encontrados.sort(key=lambda x: (x[0] - x[1], x[0]))
    usados = []
    for ini, fin, clave in encontrados:
        if any(ini < f and fin > i for i, f, _ in usados):
            continue  # "lujan de cuyo" ya cubre "lujan"
        usados.append((ini, fin, clave))
    for ini, fin, clave in sorted(usados):
        previa = t[:ini].split()[-1:] or [""]
        if previa[0] in ("de", "desde", "del", "origen"):
            p.origen = clave
        else:
            p.destino = clave

    # Destino libre: "DESTINO <dirección>" cuando no coincide con ningún lugar conocido
    if p.destino is None:
        m_dest = re.search(r'\bdestino\s+(.+?)(?=\s+(?:tr|tractor|vl|ba|batea)\s*\d|\s*$)',
                           texto, re.IGNORECASE)
        if m_dest:
            texto_dest = m_dest.group(1).strip()
            if len(texto_dest) >= 5:
                p.destino_libre_texto = texto_dest.upper()

    # Origen libre: "ORIGEN <dirección>" cuando no coincide con ningún lugar conocido
    if p.origen is None:
        m_orig = re.search(r'\borigen\s+(.+?)(?=\s+destino\b|\s+(?:tr|tractor|vl|ba|batea)\s*\d|\s*$)',
                           texto, re.IGNORECASE)
        if m_orig:
            texto_orig = m_orig.group(1).strip()
            if len(texto_orig) >= 5:
                p.origen_libre_texto = texto_orig.upper()

    p.chofer_dni, ambiguo = chofer_mencionado(texto, flota)
    if ambiguo:
        p.avisos.append("El nombre del chofer coincide con más de uno de la lista.")
    es_pedido = p.pide_guia or p.destino or p.destino_libre_texto or p.tractor or p.batea or p.cantera  # "BA20" solo: respuesta a ¿qué batea?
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


EJES_BATEA = 3  # casi todas las bateas tienen 3 ejes; las que no, se cargan con /batea BA23 AB123CD 2 ejes


def ejes_batea(flota, ba):
    return int((flota.get("ejes_bateas") or {}).get(ba, EJES_BATEA))


def aplicar_cambios(flota, cambios):
    """Flota base + cambios de propios hechos por Telegram (batea nueva, vendida, cambio de conjunto, tractor).
    Los ejes del conjunto se calculan siempre: ejes del tractor + ejes de su batea (por eso al cambiar de
    batea se acomodan solos). En la flota base, "ejes" es el total con su batea de siempre."""
    f = copy.deepcopy(flota)
    f.setdefault("bateas_de_baja", [])
    for t in f["tractores"].values():
        if "ejes_tractor" not in t:
            con_batea = t.get("batea") and not t.get("sin_batea")
            t["ejes_tractor"] = t["ejes"] - ejes_batea(f, t["batea"]) if con_batea else t["ejes"]
        # Sin parejas fijas: la batea de la flota base solo sirvió para saber los ejes del tractor.
        t.pop("batea", None)
    for c in cambios:
        op = c["op"]
        if op == "tractor":
            t = f["tractores"].setdefault(c["tr"], {"origen": "lujan"})
            t["dominio"] = c["dominio"]
            # 2 o 3: los ejes del tractor solo. 4 o más: el total con una batea (se le restan los de la batea).
            n = int(c["ejes"])
            t["ejes_tractor"] = n if n <= 3 else n - (ejes_batea(f, c["ba"]) if c.get("ba") else EJES_BATEA)
            if c.get("dni"):
                t["chofer"] = c["dni"]
        elif op == "batea":
            f["bateas"][c["ba"]] = c["dominio"]
            if c.get("ejes"):
                f.setdefault("ejes_bateas", {})[c["ba"]] = int(c["ejes"])
            f["bateas_de_baja"] = [d for d in f["bateas_de_baja"] if d != c["dominio"]]
        elif op == "baja":
            dominio = f["bateas"].pop(c["ba"], None)
            if dominio and dominio not in f["bateas_de_baja"]:
                f["bateas_de_baja"].append(dominio)
        elif op == "chofer":
            ya = next((x for x in f["choferes"] if x["dni"] == c["dni"]), None)
            if ya:
                ya["nombre"] = c["nombre"]
            else:
                ya = {"nombre": c["nombre"], "dni": c["dni"]}
                f["choferes"].append(ya)
            if c.get("empresa"):  # choferes de otras empresas (/Equipo/Choferes TRANSPORTES PEREZ)
                ya["empresa"] = c["empresa"]
        elif op == "lugar":  # /direcciones Nombre; dirección
            f["lugares"][c["clave"]] = {k: c[k] for k in ("nombre", "alias", "buscar", "provincia", "depto",
                                                            "direccion") if k in c}
        elif op == "cantera":  # /cantera CUIT RAZÓN SOCIAL
            base = f.setdefault("canteras", {}).setdefault(c["clave"], {"nombre": c["nombre"], "alias": []})
            base["alias"] = list(dict.fromkeys(list(base["alias"]) + c["alias"]))
            base.update(cuit=c["cuit"], razon_social=c["razon_social"])
        elif op == "conjunto" and c["tr"] in f["tractores"]:  # hoy solo asigna el chofer habitual
            if c.get("dni"):
                f["tractores"][c["tr"]]["chofer"] = c["dni"]
    for t in f["tractores"].values():
        t["ejes"] = t["ejes_tractor"]  # los del tractor solo; el total se suma con la batea de cada pedido
    return f


def dueño_habitual(flota, tractor):
    """El chofer asignado a ese tractor en la flota, si hay uno."""
    dni = (flota["tractores"].get(tractor) or {}).get("chofer")
    return chofer_por_dni(flota, dni) if dni else None


def tractores_de(flota, dni):
    """Los tractores asignados a un chofer (puede tener más de uno, ej. Torres: TR18 y TR14)."""
    return sorted(k for k, t in flota["tractores"].items() if t.get("chofer") == dni)


def chofer_por_dni(flota, dni):
    dni = re.sub(r"\D", "", str(dni))
    return next((c for c in flota["choferes"] if c["dni"] == dni), None)


def pesos(flota, ejes):
    regla = flota["pesos_por_ejes"].get(str(ejes))
    if not regla:
        return None
    return {"tara": regla["tara"], "neto": regla["neto"], "bruto": regla["tara"] + regla["neto"]}
