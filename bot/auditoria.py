"""/auditoria: cuenta las guías de un período y dice qué entrega falló (pedido de Marcelo, 09/12/2026).

Dos fuentes: los pedidos que guarda el bot (60 días) y el listado de la página de Minería, que es la verdad
de lo emitido. Guía "del bot" = pedido emitido con guia_id; guía "cargada en la web" = está en Minería y no
pasó por el bot. Cada guía del bot anota al emitirse (desde el 09/12) si llegó el aviso al chofer
(chofer_avisado), el PDF al chofer (pdf_chofer), la copia de Marcelo (pdf_admin) y el aviso a la app de
equipos (aviso_app: "ok", "repetida" o "falló: motivo"). Lo de antes no se anotaba: cuenta como "sin dato".
Acá solo se cuenta; leer Minería y reenviar lo hace flujo.Bot.
"""
from collections import Counter
from datetime import datetime, timedelta

from . import guia as G

DIAS_POR_DEFECTO, DIAS_MAX = 7, 60  # el estado guarda 60 días de pedidos (Estado.podar)
NOMBRES = {"a_mano": "a mano", "rechazada": "rechazadas", "revisar": "a revisar", "prueba": "en modo prueba",
           "cancelado": "canceladas", "vencido": "vencidas", "ensayo": "de ensayo"}
ENTREGAS = (("chofer", "chofer_avisado", "Aviso al chofer"), ("pdf_chofer", "pdf_chofer", "PDF al chofer"),
            ("pdf_admin", "pdf_admin", "Tu copia del PDF"))
MAX_PROBLEMAS = 15
# El aviso a la app de equipos existe desde el 27/11/2026 (commit 21f4cb9): lo anterior nunca se mandó ni se perdió,
# así que no se cuenta en la columna de la app ni se reenvía (la app no tiene por qué recibir viajes viejos).
APP_DESDE = "2026-11-27"


def desde_de(arg, ahora):
    """'' = últimos 7 días (con hoy); '30' = 30 días; 'hoy'; '27/11' = desde esa fecha. Tope: 60 días.
    Devuelve AAAA-MM-DD, o None si no se entiende."""
    arg, hoy = (arg or "").strip().lower(), ahora.date()
    tope = hoy - timedelta(days=DIAS_MAX - 1)
    if arg in ("", "semana"):
        return (hoy - timedelta(days=DIAS_POR_DEFECTO - 1)).isoformat()
    if arg == "hoy":
        return hoy.isoformat()
    if arg in ("mes", "todo"):
        return (hoy - timedelta(days=29) if arg == "mes" else tope).isoformat()
    if arg.isdigit():
        return max(hoy - timedelta(days=int(arg) - 1), tope).isoformat()
    for fmt in ("%d/%m/%Y", "%d/%m", "%d-%m-%Y", "%d-%m"):
        try:
            d = datetime.strptime(arg, fmt).date()
        except ValueError:
            continue
        if "%Y" not in fmt:
            d = d.replace(year=hoy.year if d <= hoy else hoy.year - 1)
        return max(min(d, hoy), tope).isoformat()
    return None


def fecha_mineria(g):
    """Día (hora argentina) de una guía del listado de Minería, o '' si no tiene fecha."""
    try:
        return datetime.fromisoformat(str(g.get("createdAt")).replace("Z", "+00:00")).astimezone(G.ART).date().isoformat()
    except ValueError:
        return ""


def _estado_entrega(valor):
    if valor is None:
        return "sin dato"
    if isinstance(valor, str):
        return "ok" if valor in ("ok", "repetida") else "falló"
    return "ok" if valor else "falló"


def _del_periodo(pedidos, desde):
    return sorted((p for p in pedidos.values() if p.get("creado", "")[:10] >= desde), key=lambda p: p["creado"])


def emitidas(pedidos, desde):
    return [p for p in _del_periodo(pedidos, desde) if p.get("estado") == "emitida" and p.get("guia_id")]


def pendientes_app(pedidos, desde):
    """Guías del bot cuyo aviso a la app falló o no se sabe: las que hay que reenviar (la app ignora repetidas)."""
    return [p for p in emitidas(pedidos, desde) if _con_app(p) and _estado_entrega(p.get("aviso_app")) != "ok"]


def _con_app(p):
    return p.get("creado", "")[:10] >= APP_DESDE


def contar(pedidos, guias_mineria, desde, abiertos=(), pedidas=None):
    """Los números de la auditoría. guias_mineria=None: no se pudo leer la página (se cuenta solo el bot).
    pedidas: cuántas guías se le pidieron a Minería (si devolvió todas, puede no cubrir el período)."""
    del_periodo = _del_periodo(pedidos, desde)
    con_guia = [p for p in del_periodo if p.get("estado") == "emitida" and p.get("guia_id")]
    abiertos_n = sum(1 for p in del_periodo if p.get("estado") in abiertos or p.get("estado") == "emitiendo")
    sin_guia = Counter(p.get("estado") for p in del_periodo
                       if p not in con_guia and p.get("estado") not in abiertos and p.get("estado") != "emitiendo")
    entrega = {clave: Counter({"ok": 0, "falló": 0, "sin dato": 0}) for clave, _, _ in ENTREGAS}
    entrega["app"] = Counter({"ok": 0, "falló": 0, "sin dato": 0})
    problemas = []
    for p in con_guia:
        fallas = []
        for clave, campo, nombre in ENTREGAS + ((("app", "aviso_app", "App de equipos"),) if _con_app(p) else ()):
            e = _estado_entrega(p.get(campo))
            entrega[clave][e] += 1
            if e == "falló":
                fallas.append(nombre.lower())
        if fallas:
            problemas.append((p, fallas))
    r = {"desde": desde, "pedidos": len(del_periodo), "emitidas": con_guia, "sin_guia": dict(sin_guia),
         "abiertos": abiertos_n, "entrega": {k: dict(v) for k, v in entrega.items()}, "problemas": problemas,
         "trabadas": [p for p in del_periodo if p.get("estado") in ("revisar", "rechazada")], "mineria": None}
    if guias_mineria is not None:
        en_periodo = [g for g in guias_mineria if fecha_mineria(g) >= desde]
        ids_bot = {p["guia_id"] for p in con_guia}
        ids_min = {g.get("_id") for g in en_periodo}
        mas_vieja = min((fecha_mineria(g) for g in guias_mineria if fecha_mineria(g)), default="")
        completo = pedidas is None or len(guias_mineria) < pedidas or (mas_vieja and mas_vieja < desde)
        r["mineria"] = {"total": len(en_periodo), "del_bot": len(ids_min & ids_bot),
                        "a_mano": [g for g in en_periodo if g.get("_id") not in ids_bot],
                        "faltan": [p for p in con_guia if p["guia_id"] not in ids_min] if completo else [],
                        "completo": bool(completo)}
    return r


def _corto(fecha):
    return f"{fecha[8:10]}/{fecha[5:7]}"


def _cuenta(c):
    partes = [f"{c.get('ok', 0)} ok"] + [f"{c[k]} {k}" for k in ("falló", "sin dato") if c.get(k)]
    return " · ".join(partes)


def texto(r, con_app=False, error_mineria=None):
    """Las líneas del mensaje de /auditoria."""
    hoy = datetime.now(G.ART).date().isoformat()
    emit = len(r["emitidas"])
    sin = sum(r["sin_guia"].values())
    lineas = [f"🔎 Auditoría del {_corto(r['desde'])} al {_corto(hoy)}",
              f"Pedidos al bot: {r['pedidos']}",
              f"✅ Con guía: {emit}"]
    if sin:
        motivos = " · ".join(f"{NOMBRES.get(k, k)} {n}" for k, n in sorted(r["sin_guia"].items(), key=lambda x: -x[1]))
        lineas.append(f"❌ Sin guía: {sin} ({motivos})")
    if r["abiertos"]:
        lineas.append(f"⏳ Abiertos: {r['abiertos']}")
    m = r["mineria"]
    lineas.append("")
    if m is None:
        lineas.append(f"📄 No pude leer la página de Minería{': ' + str(error_mineria)[:200] if error_mineria else ''}. "
                      "Cuento solo lo del bot.")
    else:
        lineas.append(f"📄 Página de Minería: {m['total']} guías")
        lineas.append(f"• del bot: {m['del_bot']} · cargadas en la web: {len(m['a_mano'])}")
        if not m["completo"]:
            lineas.append("⚠️ La página no devolvió todo el período: el cruce puede estar incompleto.")
        if m["faltan"]:
            lineas.append(f"⚠️ Emitidas por el bot que NO aparecen en Minería: {len(m['faltan'])} "
                          f"({', '.join(p['guia_id'][-6:] for p in m['faltan'][:5])})")
    if emit:
        lineas += ["", f"📬 Entrega de las {emit} guías del bot"]
        lineas += [f"• {nombre}: {_cuenta(r['entrega'][clave])}" for clave, _, nombre in ENTREGAS]
        if con_app:
            lineas.append(f"• App de equipos (desde {_corto(APP_DESDE)}): {_cuenta(r['entrega']['app'])}")
        if any(c.get("sin dato") for c in r["entrega"].values()):
            lineas.append("«sin dato» = guías de antes del 09/12, cuando el bot no lo anotaba.")
    problemas = [(p, [f for f in fallas if con_app or f != "app de equipos"]) for p, fallas in r["problemas"]]
    problemas = [(p, f) for p, f in problemas if f]
    if problemas:
        lineas += ["", f"Con algo que falló: {len(problemas)}"]
        lineas += [f"• {_corto(p['creado'][:10])} {p['creado'][11:16]} {p['nombre'].title()} · guía …{p['guia_id'][-6:]}: "
                   f"{', '.join(f)}" for p, f in problemas[:MAX_PROBLEMAS]]
        if len(problemas) > MAX_PROBLEMAS:
            lineas.append(f"… y {len(problemas) - MAX_PROBLEMAS} más.")
    if r["trabadas"]:
        lineas += ["", f"Para revisar: {len(r['trabadas'])}"]
        lineas += [f"• {_corto(p['creado'][:10])} {p['nombre'].title()}: {(p.get('motivo') or p['estado'])[:120]}"
                   for p in r["trabadas"][:MAX_PROBLEMAS]]
    return lineas
