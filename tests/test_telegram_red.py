"""Un corte de red con Telegram (Connection reset) no puede dejar al chofer sin su guía.

Visto el 09/12/2026: la guía se emitió en Minería, pero el sendMessage al chofer cortó con
"URLError: [Errno 104] Connection reset by peer" y se perdieron el aviso, el PDF y la copia de Marcelo.
"""
import io
import json
import unittest
import urllib.error
from unittest import mock

from bot import telegram as T


class Respuesta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ok(resultado):
    return Respuesta(json.dumps({"ok": True, "result": resultado}).encode())


def corte():
    return urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))


class TelegramReintenta(unittest.TestCase):
    def setUp(self):
        self.tg = T.Telegram("TOKEN")
        p = mock.patch.object(T.time, "sleep")
        self.addCleanup(p.stop)
        self.dormidas = p.start()

    def test_un_corte_de_red_se_reintenta_y_el_mensaje_sale(self):
        with mock.patch.object(T.urllib.request, "urlopen", side_effect=[corte(), ok({"message_id": 7})]) as u:
            r = self.tg.enviar(123, "✅ Guía emitida")
        self.assertEqual(r, {"message_id": 7})
        self.assertEqual(u.call_count, 2)

    def test_timeout_tambien_se_reintenta(self):
        with mock.patch.object(T.urllib.request, "urlopen", side_effect=[TimeoutError(), ok(True)]) as u:
            self.assertTrue(self.tg.enviar(123, "hola"))
        self.assertEqual(u.call_count, 2)

    def test_si_la_red_sigue_cortada_avisa_con_el_error_original(self):
        with mock.patch.object(T.urllib.request, "urlopen", side_effect=[corte() for _ in range(5)]) as u:
            with self.assertRaises(urllib.error.URLError):
                self.tg.enviar(123, "hola")
        self.assertEqual(u.call_count, 3)

    def test_un_error_http_no_se_reintenta(self):
        err = urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b'{"ok":false}'))
        with mock.patch.object(T.urllib.request, "urlopen", side_effect=[err]) as u:
            with self.assertRaises(RuntimeError):
                self.tg.enviar(123, "hola")
        self.assertEqual(u.call_count, 1)


if __name__ == "__main__":
    unittest.main()
