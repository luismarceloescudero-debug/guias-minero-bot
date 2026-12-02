"""Aviso al instante al tocar un botón (02/12/2026).

Caso real: el chofer tocaba un botón, no pasaba nada visible durante 30 a 90 segundos (lo que tarda en
arrancar el bot en GitHub), tocaba una y otra vez y el bot nunca decía "aguardá". Ahora Telegram le manda
cada mensaje al instante al Worker de Cloudflare (webhook), que contesta "⏳ Recibido, aguardá" y cambia los
botones por "⏳ En proceso… aguardá"; el bot lee esos mensajes de la cola del Worker (GET /cola).
"""
import io
import json
import unittest
from unittest import mock

from bot.flujo import ESPERA_BOTON
from bot.telegram import Telegram
from tests import test_bot as T
from tests.test_bot import ADMIN, CHOFER, boton


class Respuesta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestColaDelWorker(unittest.TestCase):
    def test_con_cola_lee_del_worker_con_su_clave(self):
        pedidos = []

        def urlopen(req, timeout):
            pedidos.append((req.full_url, req.get_header("Authorization"), timeout))
            return Respuesta(json.dumps({"ok": True, "result": [{"update_id": 7}]}).encode())

        tg = Telegram("tok", cola=("https://w.dev/", "secreta"))
        with mock.patch("bot.telegram.urllib.request.urlopen", side_effect=urlopen):
            self.assertEqual(tg.novedades(7, espera=20), [{"update_id": 7}])
        url, auth, timeout = pedidos[0]
        self.assertEqual(url, "https://w.dev/cola?offset=7&espera=20")
        self.assertEqual(auth, "Bearer secreta")
        self.assertGreater(timeout, 20)

    def test_sin_cola_sigue_leyendo_telegram(self):
        pedidos = []

        def urlopen(req, timeout):
            pedidos.append(req.full_url)
            return Respuesta(json.dumps({"ok": True, "result": []}).encode())

        with mock.patch("bot.telegram.urllib.request.urlopen", side_effect=urlopen):
            Telegram("tok").novedades(3)
        self.assertTrue(pedidos[0].endswith("/getUpdates"))

    def test_cola_sin_permiso_es_error_claro_sin_la_clave(self):
        import urllib.error

        def urlopen(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, "No", {}, io.BytesIO(b"No"))

        tg = Telegram("tok", cola=("https://w.dev", "secreta"))
        with mock.patch("bot.telegram.urllib.request.urlopen", side_effect=urlopen):
            with self.assertRaises(RuntimeError) as e:
                tg.novedades(1)
        self.assertIn("403", str(e.exception))
        self.assertNotIn("secreta", str(e.exception))


def tocar(uid, data, chat_tipo="private", responde_a=None):
    u = boton(uid, data)
    m = u["callback_query"]["message"]
    m["chat"]["type"] = chat_tipo
    m["reply_markup"] = {"inline_keyboard": [[{"text": "✅ Sí", "callback_data": data}]]}
    if responde_a:
        m["reply_to_message"] = {"from": {"id": responde_a}}
    return u


class TestBotonesQueElWorkerTapo(unittest.TestCase):
    """El Worker cambia los botones por "⏳ En proceso"; si el bot después NO resuelve ese botón (no era
    para quien lo tocó, el pedido ya no existe, etc.), tiene que devolver los botones originales para que
    no quede un "⏳" eterno."""
    setUp, tearDown, pedir, alta = T.TestFlujo.setUp, T.TestFlujo.tearDown, T.TestFlujo.pedir, T.TestFlujo.alta

    def puestos(self):
        return getattr(self.tg, "puestos", [])

    def test_boton_no_resuelto_vuelve_a_tener_sus_botones(self):
        u = tocar(CHOFER, "si:no-existe")
        self.bot.procesar(u)
        self.assertEqual(self.puestos(), [(CHOFER, 99, u["callback_query"]["message"]["reply_markup"])])

    def test_boton_resuelto_no_se_restaura(self):
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        clave = list(self.estado.d["pedidos"])[-1]
        self.bot.procesar(tocar(CHOFER, f"si:{clave}"))
        self.assertEqual(self.puestos(), [])

    def test_el_boton_de_espera_no_hace_nada(self):
        self.bot.procesar(tocar(CHOFER, "espera"))
        self.assertEqual(self.puestos(), [])

    def test_en_grupo_el_boton_de_otro_no_lo_toco_el_worker(self):
        self.bot.procesar(tocar(ADMIN + 1, "si:no-existe", chat_tipo="group", responde_a=CHOFER))
        self.assertEqual(self.puestos(), [])

    def test_el_texto_del_boton_de_espera_es_el_mismo_que_pone_el_worker(self):
        with open("cloudflare/worker.js", encoding="utf-8") as f:
            self.assertIn(f'ESPERA_BOTON = "{ESPERA_BOTON}"', f.read())
