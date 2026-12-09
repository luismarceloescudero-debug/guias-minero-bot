"""F3: el bot avisa cada guía emitida a la app de equipos (mejor esfuerzo: nunca frena ni rompe una emisión)."""
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from bot.aviso_app import AvisoApp, desde_entorno
from bot.flujo import Bot, Estado
from tests.test_bot import ADMIN, CHOFER, FLOTA, FakeSistema, FakeTG, boton, msg


class RespuestaOk:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b'{"ok":true}'


class TestAvisoApp(unittest.TestCase):
    def test_sin_url_o_sin_clave_no_avisa(self):
        self.assertIsNone(desde_entorno({}))
        self.assertIsNone(desde_entorno({"APP_URL": "https://x.workers.dev"}))
        con_bom = desde_entorno({"APP_URL": "\ufeffhttps://x.workers.dev\n", "APP_CLAVE": "\ufeffk"})
        self.assertEqual((con_bom.url, con_bom._clave), ("https://x.workers.dev", "k"))
        self.assertIsNone(desde_entorno({"APP_CLAVE": "k"}))
        self.assertIsNotNone(desde_entorno({"APP_URL": "https://x.workers.dev/", "APP_CLAVE": "k"}))

    def test_manda_un_post_con_la_clave_en_el_encabezado_y_json(self):
        with mock.patch("urllib.request.urlopen", return_value=RespuestaOk()) as uo:
            ok = AvisoApp("https://x.workers.dev/", "clave-secreta").avisar({"guia_id": "abc123", "fecha": "2026-11-27"})
        self.assertTrue(ok)
        req = uo.call_args[0][0]
        self.assertEqual(req.full_url, "https://x.workers.dev/api/guia")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("X-clave-guias"), "clave-secreta")
        self.assertEqual(json.loads(req.data)["guia_id"], "abc123")
        self.assertLessEqual(uo.call_args[1]["timeout"], 10)

    def test_se_presenta_con_nombre_propio_y_no_como_python_urllib(self):
        # Cloudflare corta "Python-urllib/3.x" con 403 (error 1010) antes de llegar a la app (visto el 09/12).
        with mock.patch("urllib.request.urlopen", return_value=RespuestaOk()) as uo:
            AvisoApp("https://x.workers.dev", "k").avisar({"guia_id": "abc123"})
        ua = uo.call_args[0][0].get_header("User-agent") or ""
        self.assertIn("guias-minero-bot", ua)
        self.assertNotIn("Python-urllib", ua)

    def test_si_la_app_no_responde_devuelve_falso_y_no_levanta(self):
        for error in (urllib.error.URLError("sin red"), urllib.error.HTTPError("u", 500, "x", {}, None), TimeoutError(), OSError("x"), ValueError("x")):
            with mock.patch("urllib.request.urlopen", side_effect=error):
                self.assertFalse(AvisoApp("https://x.workers.dev", "k").avisar({"guia_id": "abc123"}))

    def test_la_clave_no_aparece_en_el_mensaje_de_error(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("fallo")):
            a = AvisoApp("https://x.workers.dev", "clave-secreta")
            a.avisar({"guia_id": "abc123"})
        self.assertNotIn("clave-secreta", a.ultimo_error)


class AvisoFalso:
    def __init__(self, ok=True, falla=False):
        self.enviados, self.ok, self.falla = [], ok, falla

    def avisar(self, datos):
        if self.falla:
            raise RuntimeError("explotó")
        self.enviados.append(datos)
        return self.ok


class TestEmisionAvisa(unittest.TestCase):
    def armar(self, aviso):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.estado = Estado(Path(self.tmp.name) / "estado.json")
        self.tg, self.sis = FakeTG(), FakeSistema()
        self.bot = Bot(self.tg, self.sis, FLOTA, self.estado, ADMIN, emitir=True, aviso_app=aviso)
        self.bot.procesar(msg(CHOFER, "/alta 90000003"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))

    def emitir(self):
        self.bot.procesar(msg(CHOFER, "guia para TUNUYAN TR21 BA15 6 EJES dni 90000005", 70))

    def test_cada_guia_emitida_se_avisa_una_vez_con_sus_datos(self):
        aviso = AvisoFalso()
        self.armar(aviso)
        self.emitir()
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertEqual(len(aviso.enviados), 1)
        d = aviso.enviados[0]
        self.assertEqual(d["guia_id"], "nuevo123")
        self.assertEqual((d["tractor"], d["batea"]), ("TR21", "BA15"))
        self.assertEqual((d["tractor_dominio"], d["batea_dominio"]), ("AD291BF", "AC815JC"))
        self.assertEqual((d["dni"], d["ejes"]), ("90000005", 6))
        self.assertRegex(d["fecha"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn("Tunuyán", d["destino"])
        for k in ("chofer", "origen", "neto", "bruto"):
            self.assertIn(k, d)

    def test_si_el_aviso_falla_o_explota_la_guia_igual_queda_emitida(self):
        for aviso in (AvisoFalso(ok=False), AvisoFalso(falla=True)):
            self.armar(aviso)
            self.emitir()
            p = self.estado.d["pedidos"][f"{CHOFER}:70"]
            self.assertEqual(p["estado"], "emitida")
            self.assertEqual(p["guia_id"], "nuevo123")
            self.assertIn("Guía emitida", self.tg.a(CHOFER)[-1]["texto"])

    def test_sin_aviso_configurado_todo_sigue_igual(self):
        self.armar(None)
        self.emitir()
        self.assertEqual(self.estado.d["pedidos"][f"{CHOFER}:70"]["estado"], "emitida")

    def test_en_modo_prueba_no_se_avisa_porque_no_se_emitio(self):
        aviso = AvisoFalso()
        self.armar(aviso)
        self.bot.emitir = False
        self.emitir()
        self.assertEqual(self.sis.creadas, [])
        self.assertEqual(aviso.enviados, [])


if __name__ == "__main__":
    unittest.main()
