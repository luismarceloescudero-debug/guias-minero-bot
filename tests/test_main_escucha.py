"""La corrida sigue escuchando a Telegram un rato después de contestar (más velocidad) y deja la señal
de reintento para el despertador cuando la página de Minería está caída (02/12/2026)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bot.__main__ as M


class TGFalso:
    def __init__(self, tandas):
        self.tandas, self.esperas = list(tandas), []

    def novedades(self, offset, espera=0):
        self.esperas.append(espera)
        return self.tandas.pop(0) if self.tandas else []

    def enviar(self, *a, **k):
        self.enviados = getattr(self, "enviados", []) + [a]
        return {}


class BotFalso:
    def __init__(self, reintentos=False):
        self.procesados, self.admin, self.reintentos = [], 1, reintentos

    def __getattr__(self, nombre):  # cargar_menu, revisar_colgados, resumen_diario, medir_demora...
        return lambda *a, **k: None

    def procesar(self, u):
        self.procesados.append(u["update_id"])

    def hay_reintentos(self):
        return self.reintentos


def reloj(paso=10):
    """Cada consulta al reloj avanza `paso` segundos (como si cada escucha tardara eso)."""
    t = [-paso]

    def ahora():
        t[0] += paso
        return t[0]
    return ahora


class TestEscucha(unittest.TestCase):
    def correr(self, tandas, reloj, reintentos=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ruta = Path(tmp.name) / "estado" / "estado.json"
        tg, bot = TGFalso(tandas), BotFalso(reintentos)
        env = {"TELEGRAM_TOKEN": "t", "ADMIN_CHAT_ID": "1", "GUIAS_EMAIL": "e", "GUIAS_PASSWORD": "p",
               "ESTADO_PATH": str(ruta)}
        with mock.patch.dict(os.environ, env), mock.patch.object(M, "Telegram", return_value=tg), \
                mock.patch.object(M, "Bot", return_value=bot), mock.patch.object(M, "cargar_flota"), \
                mock.patch.object(M, "cargar_env"), mock.patch.object(M.time, "monotonic", side_effect=reloj):
            M.main([])
        return tg, bot, ruta.parent / "reintentar"

    def test_sin_mensajes_termina_enseguida(self):
        tg, bot, _ = self.correr([[]], reloj())
        self.assertEqual(tg.esperas, [0])

    def test_despues_de_contestar_sigue_escuchando_y_atiende_la_respuesta(self):
        # 1° tanda: el pedido. Mientras escucha llega el "Sí" del chofer. Después, silencio hasta cortar.
        tandas = [[{"update_id": 1}], [], [{"update_id": 2}]]
        tg, bot, _ = self.correr(tandas, reloj())
        self.assertEqual(bot.procesados, [1, 2])
        self.assertEqual(tg.esperas[0], 0)
        self.assertTrue(all(e == 20 for e in tg.esperas[1:-1]))  # escucha larga, respuesta al instante
        self.assertEqual(tg.esperas[-1], 0)                      # confirma lo leído antes de irse

    def test_deja_la_senal_de_reintento_y_la_borra_cuando_no_hace_falta(self):
        _, _, marca = self.correr([[]], reloj(), reintentos=True)
        self.assertTrue(marca.exists())

    def test_no_pasa_del_tope_aunque_sigan_llegando_mensajes(self):
        tandas = [[{"update_id": i}] for i in range(1, 100)]
        tg, bot, _ = self.correr(tandas, reloj())
        self.assertLess(len(bot.procesados), 30)  # el tope de la corrida (200 s) la corta antes del límite de 5 min

    def test_pedido_viejo_no_se_procesa_y_se_pide_repetirlo(self):
        import time
        ahora = int(time.time())
        viejo = {"update_id": 1, "message": {"message_id": 5, "date": ahora - 13 * 3600, "text": "tr18 ba09",
                                             "chat": {"id": 77, "type": "private"}}}
        nuevo = {"update_id": 2, "message": {"message_id": 6, "date": ahora - 3600, "text": "tr20 ba20",
                                             "chat": {"id": 77, "type": "private"}}}
        boton = {"update_id": 3, "callback_query": {"id": "x", "data": "si",
                                                    "message": {"date": ahora - 48 * 3600, "chat": {"id": 77}}}}
        tg, bot, _ = self.correr([[viejo, nuevo, boton]], reloj())
        self.assertEqual(bot.procesados, [2, 3])
        self.assertEqual(tg.enviados[0][0], 77)
        self.assertIn("pedila de nuevo", tg.enviados[0][1])
        self.assertIn("Descarté 1", tg.enviados[-1][1])  # aviso a Marcelo


if __name__ == "__main__":
    unittest.main()
