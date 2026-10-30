"""Arma una guía nueva copiando guías anteriores y pisando todos los datos del viaje."""
import copy
from datetime import datetime, timedelta, timezone

from .pedidos import RE_PATENTE, normalizar, pesos

ART = timezone(timedelta(hours=-3))  # Mendoza, sin horario de verano
CAMPOS_DESTINO = ("provinciaDestino", "depto", "localidadDestino", "destino", "solicitadoPor")
CAMPOS_ORIGEN = ("origen", "direccionOrigen", "mineral", "nro1", "ano1", "nro2", "ano2", "nro3", "ano3")


def coincide_lugar(guia, lugar, campos):
    texto = normalizar(" ".join(str(guia.get(c) or "") for c in campos))
    return any(normalizar(b) in texto for b in lugar["buscar"])


def ultima(guias, condicion):
    """La guía más reciente que cumple la condición (las guías vienen sin orden garantizado)."""
    candidatas = [g for g in guias if condicion(g)]
    candidatas.sort(key=lambda g: g.get("createdAt") or g.get("diaMovimiento") or "", reverse=True)
    return candidatas[0] if candidatas else None


def buscar_plantillas(guias, flota, conjunto, origen, destino):
    """Devuelve (base, guia_origen, guia_destino); cualquiera puede ser None."""
    dominio = conjunto["tractor_dominio"]
    base = ultima(guias, lambda g: g.get("dominio") == dominio) or ultima(guias, lambda g: True)
    lugar_o, lugar_d = flota["lugares"][origen], flota["lugares"][destino]
    g_origen = ultima(guias, lambda g: coincide_lugar(g, lugar_o, ("origen", "direccionOrigen")))
    def a_destino(g):
        return coincide_lugar(g, lugar_d, ("destino", "localidadDestino"))
    # Mejor una guía a ese destino que ya tenga bien el departamento; si no hay, cualquiera (se corrige al armar)
    g_destino = (ultima(guias, lambda g: a_destino(g) and normalizar(g.get("depto")) == normalizar(lugar_d.get("depto")))
                 or ultima(guias, a_destino))
    return base, g_origen, g_destino


def camion_propio_id(camiones, tractor, batea):
    """Id del camión de "Mis Camiones" solo si está registrado con ESA batea (o es sin batea, ej. VL11).
    Con "propio" el sistema toma el remolque del registro: un tractor registrado sin remolque (la web no
    deja la misma batea en dos tractores) da HTTP 400 "Con más de 4 ejes, la segunda patente es
    obligatoria" (30/10, TR18). En ese caso no hay id y la guía va como terceros con las patentes a mano."""
    def patentes(c):
        return {str(v).upper() for v in c.values() if isinstance(v, str)}
    exacto = [c for c in camiones if tractor in patentes(c) and (batea is None or batea in patentes(c))]
    return (exacto[0] if exacto else {}).get("_id")


def carga_maxima(cargas, ejes):
    return next((c.get("carga") for c in cargas if str(c.get("nEjes")) == str(ejes)), None)


def armar(base, g_origen, g_destino, conjunto, chofer, flota, cargas, camiones, ahora=None, lugar_destino=None):
    ahora = ahora or datetime.now(timezone.utc)
    p = pesos(flota, conjunto["ejes"])
    g = copy.deepcopy(base)
    # Lo mismo que hace "Copiar" en la web
    g["_id"] = ""
    for k in ("createdAt", "updatedAt", "__v"):
        g.pop(k, None)

    g["dominio"] = conjunto["tractor_dominio"]
    g["cantidadEjes"] = conjunto["ejes"]
    camion = g.setdefault("camion", {})
    camion["patentePrincipal"] = conjunto["tractor_dominio"]
    camion["patenteAcoplado"] = conjunto.get("batea_dominio") or ""
    propio = camion_propio_id(camiones, conjunto["tractor_dominio"], conjunto.get("batea_dominio"))
    # Propio o terceros da igual (Marcelo, 29/10): si no está en Mis Camiones va como contratado, patentes a mano
    camion["tipo"] = "propio" if propio else "contratado"
    camion["camionPropioId"] = propio or ""

    g["nombreApellido"] = chofer["nombre"].upper()
    g["dni"] = chofer["dni"]

    for k in CAMPOS_ORIGEN:
        if k in g_origen:
            g[k] = copy.deepcopy(g_origen[k])
    for k in CAMPOS_DESTINO:
        if k in g_destino:
            g[k] = copy.deepcopy(g_destino[k])
    if lugar_destino and lugar_destino.get("depto"):
        # Provincia y departamento salen del destino pedido, nunca de la copia: hay guías viejas
        # a San Martín con departamento "Godoy Cruz" por arrastrar datos de copia en copia.
        copiado = g.get("depto")
        g["provinciaDestino"] = lugar_destino["provincia"]
        g["depto"] = lugar_destino["depto"]
        if copiado and normalizar(g.get("localidadDestino")) == normalizar(copiado) != normalizar(g["depto"]):
            g["localidadDestino"] = g["depto"]  # la localidad venía con el mismo error

    g["tara"] = p["tara"]
    g["pesoNeto"] = p["neto"]
    g["peso"] = p["bruto"]
    maxima = carga_maxima(cargas, conjunto["ejes"])
    g["limiteCarga"] = maxima is not None and p["neto"] > maxima
    g["precinto"] = ""

    g["diaMovimiento"] = ahora.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    g["horaMovimiento"] = ahora.astimezone(ART).strftime("%H:%M")
    return g


def validar(g, flota, conjunto, chofer, ahora=None, lugar_destino=None):
    """Lista de errores; vacía si la guía se puede emitir."""
    ahora = ahora or datetime.now(timezone.utc)
    errores = []
    if lugar_destino:
        if lugar_destino.get("provincia") and normalizar(g.get("provinciaDestino")) != normalizar(lugar_destino["provincia"]):
            errores.append(f"La provincia de destino ({g.get('provinciaDestino')}) no es {lugar_destino['provincia']}.")
        if lugar_destino.get("depto") and normalizar(g.get("depto")) != normalizar(lugar_destino["depto"]):
            errores.append(f"El departamento de destino ({g.get('depto')}) no es {lugar_destino['depto']}.")
        if not coincide_lugar(g, lugar_destino, ("destino", "localidadDestino")):
            errores.append(f"La dirección de destino ({g.get('destino')}) no corresponde a {lugar_destino['nombre']}.")
    p = pesos(flota, conjunto["ejes"])
    if p is None:
        errores.append(f"No hay regla de pesos para {conjunto['ejes']} ejes.")
    elif (g.get("tara"), g.get("pesoNeto"), g.get("peso")) != (p["tara"], p["neto"], p["bruto"]):
        errores.append("Tara/neto/bruto no coinciden con la regla de ejes.")
    if str(g.get("cantidadEjes")) != str(conjunto["ejes"]):
        errores.append("Los ejes no coinciden con el tractor.")
    if not RE_PATENTE.match(g.get("dominio") or ""):
        errores.append(f"Dominio inválido: {g.get('dominio')}")
    acoplado = (g.get("camion") or {}).get("patenteAcoplado") or ""
    if acoplado in flota.get("bateas_de_baja", []):
        errores.append(f"La batea {acoplado} está dada de baja.")
    if int(conjunto["ejes"]) > 4 and not RE_PATENTE.match(acoplado):
        errores.append("Con más de 4 ejes hace falta la patente de la batea.")
    camion = g.get("camion") or {}
    if camion.get("tipo") == "propio" and not camion.get("camionPropioId"):
        errores.append(f"El tractor {g.get('dominio')} figura como propio pero no está en Mis Camiones.")
    if g.get("dni") != chofer["dni"] or not g.get("nombreApellido"):
        errores.append("Conductor mal cargado.")
    if g.get("limiteCarga"):
        errores.append("El neto supera el límite de carga del sistema para esos ejes.")
    hoy = ahora.astimezone(ART).date()
    try:
        dia = datetime.fromisoformat(g["diaMovimiento"].replace("Z", "+00:00")).astimezone(ART).date()
    except (KeyError, ValueError):
        dia = None
    if dia != hoy:
        errores.append("La fecha de movimiento no es hoy.")
    return errores


def resumen(g, conjunto, origen_nombre, destino_nombre):
    ba = f" – {conjunto['batea']} ({conjunto['batea_dominio']})" if conjunto.get("batea") else ""
    return (
        f"Chofer: {g.get('nombreApellido')} (DNI {g.get('dni')})\n"
        f"Conjunto: {conjunto['tractor']} ({conjunto['tractor_dominio']}){ba} · "
        f"{'propio' if (g.get('camion') or {}).get('tipo') == 'propio' else 'terceros (no está en Mis Camiones)'}\n"
        f"Ejes: {g.get('cantidadEjes')} · Tara {g.get('tara')} · Neto {g.get('pesoNeto')} · Bruto {g.get('peso')} tn\n"
        f"{origen_nombre} → {destino_nombre}\n"
        f"Origen: {g.get('direccionOrigen') or g.get('origen')}\n"
        f"Destino: {g.get('destino')}\n"
        f"Departamento: {g.get('depto') or '-'} · Localidad: {g.get('localidadDestino') or '-'} · "
        f"Provincia: {g.get('provinciaDestino')}\n"
        f"Fecha: hoy {g.get('horaMovimiento')}"
    )
