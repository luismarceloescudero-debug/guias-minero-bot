"""/auditoria: cuenta las guías de un período, cruza con la página de Minería y dice qué entrega falló.

Spec (09/12/2026, pedido de Marcelo: "contabilizar bien las guías emitidas, con o sin errores"):
- Pedidos al bot del período: con guía, sin guía (por motivo) y abiertos. Suman el total.
- Página de Minería (la verdad de lo emitido): total, cuántas son del bot y cuántas se cargaron a mano en
  la web. Una guía del bot que no aparece en Minería se marca, solo si el listado cubre todo el período.
- Entrega de cada guía del bot: aviso al chofer, PDF al chofer, copia de Marcelo y aviso a la app de
  equipos: ok / falló / sin dato (lo de antes del 09/12, cuando no se anotaba).
- Botón para reenviar a la app los avisos que fallaron o no tienen dato. La app ignora los repetidos.
- Solo Marcelo (o un ayudante con permiso "auditoria"); el reenvío, solo Marcelo.
"""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from bot import auditoria as A
from bot import guia as G
from bot.flujo import Bot, Estado
from bot import flujo
from tests.test_aviso_app import AvisoFalso
from tests.test_bot import ADMIN, CHOFER, FLOTA, GUIAS, FakeSistema, FakeTG, boton, msg

HOY = datetime.now(G.ART)


def dia(n, hora="10:00"):
    """ISO de hace n días, hora argentina (como p["creado"])."""
    return (HOY - timedelta(days=n)).strftime("%Y-%m-%d") + f"T{hora}:00-03:00"


def ped(n, estado="emitida", gid=None, **extra):
    p = {"estado": estado, "creado": dia(n), "nombre": "JUAN PEREZ", "destino": "tunuyan", "origen": None,
         "tractor": "TR21", "batea": "BA15", "chat": CHOFER, "texto": "guia"}
    if gid:
        p["guia_id"] = gid
    p.update(extra)
    return p


def gmin(gid, n):
    """Guía como la devuelve la página de Minería (createdAt en UTC)."""
    return {"_id": gid, "createdAt": (HOY - timedelta(days=n)).astimezone(G.ART).strftime("%Y-%m-%dT13:00:00.000Z"),
            "dominio": "AD291BF", "camion": {"patenteAcoplado": "AC815JC"}, "cantidadEjes": 6,
            "dni": "90000005", "nombreApellido": "JUAN PEREZ", "pesoNeto": 30, "peso": 45,
            "diaMovimiento": (HOY - timedelta(days=n)).strftime("%Y-%m-%dT13:00:00.000Z")}


class TestDesde(unittest.TestCase):
    def test_fechas(self):
        hoy = HOY.date()
        self.assertEqual(A.desde_de("", HOY), (hoy - timedelta(days=6)).isoformat())       # 7 días con hoy
        self.assertEqual(A.desde_de("30", HOY), (hoy - timedelta(days=29)).isoformat())
        self.assertEqual(A.desde_de("500", HOY), (hoy - timedelta(days=59)).isoformat())   # el estado guarda 60
        self.assertEqual(A.desde_de("hoy", HOY), hoy.isoformat())
        self.assertIsNone(A.desde_de("cualquier cosa", HOY))
        f = (hoy - timedelta(days=3))
        self.assertEqual(A.desde_de(f.strftime("%d/%m"), HOY), f.isoformat())


class TestContar(unittest.TestCase):
    def setUp(self):
        self.pedidos = {
            "a": ped(1, gid="g1", chofer_avisado=True, pdf_chofer=True, pdf_admin=True, aviso_app="ok"),
            "b": ped(2, gid="g2", chofer_avisado=False, pdf_chofer=False, pdf_admin=False, aviso_app="falló: HTTP 403"),
            "c": ped(3, gid="g3"),                               # de antes: sin dato
            "d": ped(2, estado="a_mano", motivo="no hay guías anteriores"),
            "e": ped(2, estado="cancelado"),
            "f": ped(1, estado="confirmar"),                     # abierto
            "viejo": ped(20, gid="g0"),                          # fuera del período
        }
        self.desde = A.desde_de("7", HOY)

    def test_pedidos_con_guia_sin_guia_y_abiertos_suman_el_total(self):
        r = A.contar(self.pedidos, None, self.desde, abiertos=("confirmar",))
        self.assertEqual(r["pedidos"], 6)
        self.assertEqual(len(r["emitidas"]), 3)
        self.assertEqual(r["sin_guia"], {"a_mano": 1, "cancelado": 1})
        self.assertEqual(r["abiertos"], 1)
        self.assertEqual(len(r["emitidas"]) + sum(r["sin_guia"].values()) + r["abiertos"], r["pedidos"])

    def test_entrega_ok_fallo_y_sin_dato(self):
        r = A.contar(self.pedidos, None, self.desde, abiertos=("confirmar",))
        self.assertEqual(r["entrega"]["chofer"], {"ok": 1, "falló": 1, "sin dato": 1})
        self.assertEqual(r["entrega"]["app"], {"ok": 1, "falló": 1, "sin dato": 1})
        self.assertEqual(r["entrega"]["pdf_admin"], {"ok": 1, "falló": 1, "sin dato": 1})
        self.assertEqual([p["guia_id"] for p in A.pendientes_app(self.pedidos, self.desde)], ["g3", "g2"])

    def test_cruza_con_mineria(self):
        mineria = [gmin("g1", 1), gmin("g2", 2), gmin("web1", 2), gmin("web2", 4), gmin("viejaweb", 20)]
        r = A.contar(self.pedidos, mineria, self.desde, abiertos=("confirmar",), pedidas=200)
        m = r["mineria"]
        self.assertEqual((m["total"], m["del_bot"], len(m["a_mano"])), (4, 2, 2))
        self.assertTrue(m["completo"])
        self.assertEqual([p["guia_id"] for p in m["faltan"]], ["g3"])  # el bot la emitió y Minería no la tiene

    def test_si_minería_no_cubre_el_periodo_no_acusa_faltantes(self):
        mineria = [gmin("g1", 1), gmin("g2", 2)]
        r = A.contar(self.pedidos, mineria, self.desde, abiertos=("confirmar",), pedidas=2)
        self.assertFalse(r["mineria"]["completo"])
        self.assertEqual(r["mineria"]["faltan"], [])

    def test_texto_legible(self):
        mineria = [gmin("g1", 1), gmin("g2", 2), gmin("web1", 2), gmin("viejaweb", 20)]
        t = "\n".join(A.texto(A.contar(self.pedidos, mineria, self.desde, abiertos=("confirmar",), pedidas=200),
                              con_app=True))
        for esperado in ("Auditoría", "Pedidos al bot: 6", "Con guía: 3", "Sin guía: 2", "a mano 1",
                         "Abiertos: 1", "Página de Minería: 3", "cargadas en la web: 1", "App de equipos",
                         "1 sin dato", "g2"[:6]):
            self.assertIn(esperado, t)


class TestAppDesde(unittest.TestCase):
    """El aviso a la app existe desde el 27/11: lo anterior no es un aviso perdido (no se cuenta ni se reenvía)."""
    def setUp(self):
        self.pedidos = {"a": ped(1, gid="g1", aviso_app="ok"), "b": ped(2, gid="g2", aviso_app="falló: HTTP 403"),
                        "c": ped(3, gid="g3"), "viejo": ped(10, gid="g4")}
        self.desde = A.desde_de("30", HOY)
        self.antes, A.APP_DESDE = A.APP_DESDE, dia(3)[:10]
        self.addCleanup(setattr, A, "APP_DESDE", self.antes)

    def test_la_app_cuenta_solo_desde_que_existe_el_aviso(self):
        r = A.contar(self.pedidos, None, self.desde)
        self.assertEqual(r["entrega"]["app"], {"ok": 1, "falló": 1, "sin dato": 1})
        self.assertEqual([p["guia_id"] for p in A.pendientes_app(self.pedidos, self.desde)], ["g3", "g2"])
        self.assertIn(f"App de equipos (desde {dia(3)[8:10]}/{dia(3)[5:7]})", "\n".join(A.texto(r, con_app=True)))


class TestBotAuditoria(unittest.TestCase):
    def armar(self, aviso=None, tg=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.estado = Estado(Path(self.tmp.name) / "estado.json")
        self.tg, self.sis = tg or FakeTG(), FakeSistema()
        self.aviso = aviso
        self.bot = Bot(self.tg, self.sis, FLOTA, self.estado, ADMIN, emitir=True, aviso_app=aviso)
        self.bot.procesar(msg(CHOFER, "/alta 90000003"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))

    def emitir(self, mid=70):
        self.bot.procesar(msg(CHOFER, "guia para TUNUYAN TR21 BA15 6 EJES dni 90000005", mid))
        return self.estado.d["pedidos"][f"{CHOFER}:{mid}"]

    def test_al_emitir_se_anota_cada_entrega(self):
        self.armar(AvisoFalso())
        p = self.emitir()
        self.assertEqual((p["chofer_avisado"], p["pdf_chofer"], p["aviso_app"]), (True, True, "ok"))

    def test_aviso_a_la_app_fallido_queda_anotado(self):
        self.armar(AvisoFalso(ok=False))
        self.assertTrue(self.emitir()["aviso_app"].startswith("falló"))

    def test_si_telegram_corta_al_avisar_al_chofer_queda_anotado(self):
        class TGCorta(FakeTG):
            def enviar(s, chat_id, texto, responder_a=None, botones=None):
                if chat_id == CHOFER and texto.startswith("✅ Guía emitida"):
                    raise OSError("Connection reset by peer")
                return super().enviar(chat_id, texto, responder_a, botones)
        self.armar(AvisoFalso(), tg=TGCorta())
        with self.assertRaises(OSError):
            self.emitir()
        p = self.estado.d["pedidos"][f"{CHOFER}:70"]
        self.assertEqual((p["estado"], p["chofer_avisado"]), ("emitida", False))

    def test_auditoria_solo_para_marcelo_y_con_boton_de_reenvio(self):
        self.armar(AvisoFalso(ok=False))
        self.emitir()
        self.sis.guias = lambda n=200: list(GUIAS) + [dict(GUIAS[0], _id="nuevo123", createdAt=dia(0)[:19] + ".000Z")]
        self.bot.procesar(msg(CHOFER, "/auditoria", 80))
        self.assertNotIn("Auditoría", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/auditoria 30", 81))
        r = self.tg.a(ADMIN)[-1]
        self.assertIn("Auditoría", r["texto"])
        self.assertIn("Con guía: 1", r["texto"])
        datos = [d for fila in r["botones"] for _, d in fila]
        self.assertTrue(any(d.startswith("reenviar_app:") for d in datos))

    def test_reenvio_manda_los_pendientes_y_los_marca(self):
        self.armar(AvisoFalso(ok=False))
        p = self.emitir()
        self.aviso.ok = {"ok": True, "repetida": False}
        self.aviso.enviados.clear()
        self.bot.procesar(boton(CHOFER, f"reenviar_app:{A.desde_de('30', HOY)}"))  # no es Marcelo
        self.assertEqual(self.aviso.enviados, [])
        self.bot.procesar(boton(ADMIN, f"reenviar_app:{A.desde_de('30', HOY)}"))
        self.assertEqual([d["guia_id"] for d in self.aviso.enviados], ["nuevo123"])
        self.assertEqual(self.aviso.enviados[0]["tractor"], "TR21")
        self.assertEqual(p["aviso_app"], "ok")
        self.assertIn("1 nuevos", self.tg.a(ADMIN)[-1]["texto"])
        self.aviso.enviados.clear()
        self.bot.procesar(boton(ADMIN, f"reenviar_app:{A.desde_de('30', HOY)}"))  # ya no queda nada
        self.assertEqual(self.aviso.enviados, [])


    def test_reenvio_por_tandas_para_no_pasarse_del_tiempo_de_la_corrida(self):
        self.armar(AvisoFalso({"ok": True, "repetida": False}))
        for i, gid in enumerate(("a" * 24, "b" * 24)):
            self.estado.d["pedidos"][f"x:{i}"] = ped(1, gid=gid, nombre="JUAN PEREZ", hora=i)
        self.sis.guias = lambda n=200: [gmin("a" * 24, 1), gmin("b" * 24, 1)]
        antes, flujo.TIEMPO_REENVIO = flujo.TIEMPO_REENVIO, -1   # se acaba el tiempo después de cada aviso
        self.addCleanup(setattr, flujo, "TIEMPO_REENVIO", antes)
        desde = A.desde_de("30", HOY)
        self.bot.procesar(boton(ADMIN, f"reenviar_app:{desde}"))
        self.assertEqual(len(self.aviso.enviados), 1)
        r = self.tg.a(ADMIN)[-1]
        self.assertIn("1 nuevos", r["texto"])
        self.assertIn("0 fallaron", r["texto"])
        self.assertIn("Quedan 1", r["texto"])
        self.assertEqual([d for fila in r["botones"] for _, d in fila], [f"reenviar_app:{desde}"])
        self.assertEqual(sum(1 for p in self.estado.d["pedidos"].values() if p.get("aviso_app") == "ok"), 1)
        self.bot.procesar(boton(ADMIN, f"reenviar_app:{desde}"))
        self.assertEqual(len(self.aviso.enviados), 2)
        self.assertNotIn("Quedan", self.tg.a(ADMIN)[-1]["texto"])

if __name__ == "__main__":
    unittest.main()
