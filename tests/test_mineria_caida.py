"""Página de Minería caída, reintentos solos, mensajes honestos y aviso de demora (02/12/2026).

Caso real 01/12: POST /login devolvió HTTP 503 (página HTML «Servicio no disponible»). El bot le dijo al
chofer "Marcelo lo está viendo" (falso), mandó al admin 300 caracteres de HTML y nadie reintentó.
Además, "Estuve 113 minutos sin correr" fue una falsa alarma: el despertador solo arranca el bot cuando
hay mensajes, así que un rato sin pedidos no es una falla.
"""
import io
import unittest
import urllib.error
from datetime import datetime, timedelta
from unittest import mock

from bot import guia as G
from bot.sistema import ErrorSistema, Sistema
from tests import test_bot as T
from tests.test_bot import ADMIN, CHOFER, boton, msg

HTML_503 = (b'<!DOCTYPE html>\n<html lang="es">\n<head>\n    <title>Servicio no disponible</title>\n</head>\n'
            b'<body><img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAALIAAAA5"></body></html>')


def http_error(code, cuerpo=HTML_503):
    return urllib.error.HTTPError("https://x/login", code, "err", {}, io.BytesIO(cuerpo))


class TestErroresDeLaPagina(unittest.TestCase):
    def sistema(self):
        s = Sistema("a@b.c", "x")
        s.pausas = (0, 0)
        return s

    def test_503_se_explica_sin_html(self):
        s = self.sistema()
        with mock.patch("bot.sistema.urllib.request.urlopen", side_effect=lambda *a, **k: (_ for _ in ()).throw(http_error(503))):
            with self.assertRaises(ErrorSistema) as e:
                s.version()
        texto = str(e.exception)
        self.assertTrue(e.exception.caido)
        self.assertIn("página de Minería", texto)
        self.assertIn("503", texto)
        self.assertIn("Servicio no disponible", texto)
        self.assertNotIn("<", texto)          # nada de HTML crudo
        self.assertNotIn("base64", texto)

    def test_reintenta_las_consultas_antes_de_rendirse(self):
        s = self.sistema()
        llamadas = []

        def urlopen(req, timeout):
            llamadas.append(req.full_url)
            raise http_error(503)
        with mock.patch("bot.sistema.urllib.request.urlopen", side_effect=urlopen):
            with self.assertRaises(ErrorSistema):
                s.version()
        self.assertEqual(len(llamadas), 3)   # 1 + 2 reintentos

    def test_crear_una_guia_nunca_se_reintenta(self):
        """Un POST /guia repetido podría duplicar la guía: se intenta una sola vez."""
        s = self.sistema()
        s.usuario = {"_id": "u1"}
        llamadas = []

        def urlopen(req, timeout):
            llamadas.append(req.get_method())
            raise http_error(503)
        with mock.patch("bot.sistema.urllib.request.urlopen", side_effect=urlopen):
            with self.assertRaises(ErrorSistema):
                s.crear({"x": 1})
        self.assertEqual(llamadas, ["POST"])

    def test_un_4xx_no_es_pagina_caida(self):
        s = self.sistema()
        with mock.patch("bot.sistema.urllib.request.urlopen",
                        side_effect=lambda *a, **k: (_ for _ in ()).throw(http_error(401, b'{"msg":"no"}'))):
            with self.assertRaises(ErrorSistema) as e:
                s.version()
        self.assertFalse(e.exception.caido)

    def test_sin_conexion_es_pagina_caida(self):
        s = self.sistema()
        with mock.patch("bot.sistema.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(ErrorSistema) as e:
                s.version()
        self.assertTrue(e.exception.caido)


class TestReintentoSolo(unittest.TestCase):
    setUp, tearDown, pedir, alta = T.TestFlujo.setUp, T.TestFlujo.tearDown, T.TestFlujo.pedir, T.TestFlujo.alta

    def caer(self):
        self.sis.falla_login, self.sis.caido = True, True

    def pedido(self):
        return list(self.estado.d["pedidos"].values())[-1]

    def test_pagina_caida_deja_el_pedido_en_espera_y_avisa_honesto(self):
        self.alta()
        self.caer()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.assertEqual(self.pedido()["estado"], "reintentar")
        chofer = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("página de Minería", chofer)
        self.assertIn("No hace falta que la pidas de nuevo", chofer)
        self.assertNotIn("lo está viendo", chofer)
        admin = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("página de Minería", admin)
        self.assertIn("No tenés que hacer nada", admin)
        self.assertTrue(self.bot.hay_reintentos())

    def test_cuando_vuelve_la_emite_sola_y_avisa(self):
        self.alta()
        self.caer()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.assertEqual(self.sis.creadas, [])
        self.sis.falla_login = False
        self.bot.reintentar_pendientes()
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertEqual(self.pedido()["estado"], "emitida")
        self.assertTrue(any("Guía emitida" in m["texto"] for m in self.tg.a(CHOFER)))
        self.assertTrue(any("volvió" in m["texto"] for m in self.tg.a(ADMIN)))
        self.assertFalse(self.bot.hay_reintentos())

    def test_mientras_sigue_caida_no_repite_avisos(self):
        self.alta()
        self.caer()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        antes_c, antes_a = len(self.tg.a(CHOFER)), len(self.tg.a(ADMIN))
        self.bot.reintentar_pendientes()
        self.bot.reintentar_pendientes()
        self.assertEqual((len(self.tg.a(CHOFER)), len(self.tg.a(ADMIN))), (antes_c, antes_a))
        self.assertEqual(self.pedido()["reintentos"], 3)

    def test_despues_de_tres_horas_se_rinde_y_lo_dice(self):
        self.alta()
        self.caer()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        p = self.pedido()
        p["reintentar_desde"] = (datetime.now(G.ART) - timedelta(hours=3, minutes=1)).isoformat(timespec="seconds")
        self.bot.reintentar_pendientes()
        self.assertEqual(p["estado"], "consultar_admin")
        self.assertIn("Dejé de intentar", self.tg.a(CHOFER)[-1]["texto"])
        self.assertFalse(self.bot.hay_reintentos())

    def test_marcelo_puede_cancelar_un_pedido_en_espera(self):
        self.alta()
        self.caer()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        p = self.pedido()
        self.bot.procesar(boton(ADMIN, f"cancelar:{p['clave']}"))
        self.assertEqual(p["estado"], "cancelado")

    def test_otro_error_del_sistema_no_se_reintenta(self):
        """Clave mal cargada (401) no se arregla sola: va a Marcelo con Reintentar/Cancelar."""
        self.alta()
        self.sis.falla_login = True
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.assertEqual(self.pedido()["estado"], "consultar_admin")
        self.assertFalse(self.bot.hay_reintentos())

    def test_estado_cuenta_los_pedidos_en_espera(self):
        self.alta()
        self.caer()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.bot.procesar(msg(ADMIN, "/estado"))
        self.assertIn("reintentar", self.tg.a(ADMIN)[-1]["texto"])


class TestDemora(unittest.TestCase):
    """El aviso del despertador se basa en lo que esperó un mensaje real, no en el hueco entre corridas."""
    setUp, tearDown = T.TestFlujo.setUp, T.TestFlujo.tearDown

    def martes(self, h, m=0):
        d = datetime.now(G.ART).replace(hour=h, minute=m, second=0, microsecond=0)
        while d.weekday() != 1:
            d -= timedelta(days=1)
        return d

    def con_fecha(self, cuando):
        u = msg(CHOFER, "guia a tunuyan")
        u["message"]["date"] = int(cuando.timestamp())
        return u

    def test_mensaje_que_espero_mucho_avisa(self):
        ahora = self.martes(12, 27)
        self.assertTrue(self.bot.medir_demora([self.con_fecha(ahora - timedelta(minutes=15))], ahora=ahora))
        self.assertIn("esperó 15 minutos", self.tg.a(ADMIN)[-1]["texto"])

    def test_mensaje_rapido_no_avisa(self):
        ahora = self.martes(12, 27)
        self.assertFalse(self.bot.medir_demora([self.con_fecha(ahora - timedelta(minutes=1))], ahora=ahora))
        self.assertEqual(self.tg.a(ADMIN), [])

    def test_un_rato_sin_mensajes_no_es_falla(self):
        """El caso del 01/12: 113 minutos sin pedidos no es el despertador caído."""
        self.assertFalse(self.bot.medir_demora([], ahora=self.martes(12, 27)))
        self.assertEqual(self.tg.a(ADMIN), [])

    def test_mensaje_de_la_noche_no_avisa(self):
        ahora = self.martes(7, 5)
        self.assertFalse(self.bot.medir_demora([self.con_fecha(ahora - timedelta(hours=2))], ahora=ahora))

    def test_no_repite_el_aviso_en_la_misma_hora(self):
        ahora = self.martes(12, 27)
        self.bot.medir_demora([self.con_fecha(ahora - timedelta(minutes=15))], ahora=ahora)
        self.assertFalse(self.bot.medir_demora([self.con_fecha(ahora - timedelta(minutes=12))],
                                               ahora=ahora + timedelta(minutes=10)))


if __name__ == "__main__":
    unittest.main()
