import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot import guia as G
from bot.flujo import Bot, Estado
from bot.pedidos import cargar_flota, interpretar
from bot.sistema import ErrorSistema

FLOTA = cargar_flota(Path(__file__).resolve().parent.parent / "datos" / "flota.ejemplo.json")
ADMIN, CHOFER = 1000, 2000
AYER = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()[:19] + ".000Z"


def guia_previa(dominio, acoplado, origen, destino, depto, **extra):
    g = {"_id": "viejo" + dominio, "createdAt": AYER, "dominio": dominio, "cantidadEjes": 5,
         "camion": {"tipo": "Propio", "patentePrincipal": dominio, "patenteAcoplado": acoplado,
                    "camionPropioId": "x"},
         "nombreApellido": "OTRO CHOFER", "dni": "11111111", "origen": "CANTERA",
         "direccionOrigen": origen, "mineral": {"_id": "m1", "nombre": "ARIDOS"},
         "provinciaDestino": "MENDOZA", "depto": depto, "localidadDestino": depto, "destino": destino,
         "solicitadoPor": "HORMISERV SRL", "tara": 17, "pesoNeto": 25, "peso": 42,
         "precinto": "123", "diaMovimiento": AYER, "horaMovimiento": "08:00", "nro1": "DIA1"}
    g.update(extra)
    return g


GUIAS = [
    guia_previa("AD291BF", "AC815JC", "RN7 KM 1072", "RN7 LATERAL SUR KM1002", "SAN MARTIN"),
    guia_previa("AD031FG", "AE933RF", "PRIMITIVO DE LA RETA 540", "RN40 KM78", "TUNUYAN"),
    guia_previa("AD031FG", "AE933RF", "RN7 KM 1072", "RN40 KM78", "TUNUYAN",
                dni="90000001", nombreApellido="CHOFER EJEMPLO UNO COMPLETO"),
]
CAMIONES = [{"_id": "cam21", "patentePrincipal": "AD291BF", "patenteAcoplado": ""},
            {"_id": "cam20", "patentePrincipal": "AD031FG", "patenteAcoplado": "AE933RF"}]
CARGAS = [{"nEjes": 5, "carga": 30}, {"nEjes": 6, "carga": 32}, {"nEjes": 2, "carga": 10}]


class FakeTG:
    def __init__(self):
        self.enviados = []
        self.copiados = []

    def enviar(self, chat_id, texto, responder_a=None, botones=None):
        self.enviados.append({"chat": chat_id, "texto": texto, "botones": botones})
        return {"message_id": 500 + len(self.enviados)}

    def copiar(self, desde_chat, message_id, chat_id, responder_a=None):
        self.copiados.append((desde_chat, message_id, chat_id, responder_a))

    def enviar_documento(self, chat_id, url, titulo=None, responder_a=None):
        if getattr(self, "falla_pdf", False):
            raise RuntimeError("no pude subir el archivo: HTTP 404 al bajarlo; ni pasarle el link a Telegram: HTTP 400")
        self.documentos = getattr(self, "documentos", []) + [(chat_id, url)]
        return {"message_id": 900, "document": {"file_name": "guia.pdf"}}

    def responder_boton(self, *a, **k):
        pass

    def quitar_botones(self, *a, **k):
        pass

    def poner_botones(self, chat_id, message_id, markup):
        self.puestos = getattr(self, "puestos", []) + [(chat_id, message_id, markup)]

    def a(self, chat):
        return [m for m in self.enviados if m["chat"] == chat]

    def yo(self):
        return {"username": "guias_bot"}

    def enviar_foto(self, chat_id, url, titulo=None):
        self.fotos = getattr(self, "fotos", []) + [(chat_id, url, titulo)]
        return {"message_id": 800}

    def comandos(self, scope, lista):
        if getattr(self, "falla_menu", False):
            raise RuntimeError("Telegram setMyCommands: HTTP 400")
        self.menus = getattr(self, "menus", []) + [(scope, lista)]


class FakeGitHub:
    def __init__(self, falla=False):
        self.issues, self.falla = [], falla

    def crear_issue(self, titulo, cuerpo, etiquetas=()):
        if self.falla:
            raise RuntimeError("GitHub issues: HTTP 403 b'sin permiso'")
        self.issues.append((titulo, cuerpo, list(etiquetas)))
        return f"https://github.com/x/y/issues/{len(self.issues)}"


class FakeSistema:
    def __init__(self):
        self.creadas = []

    def login(self):
        if getattr(self, "falla_login", False):
            raise ErrorSistema("login: HTTP 503", caido=getattr(self, "caido", False))
        return {"_id": "u1", "estado": 1}

    def guias(self, n=200):
        return list(GUIAS)

    def cargas(self):
        return CARGAS

    def camiones(self):
        return CAMIONES

    def crear(self, g):
        self.creadas.append(g)
        return "nuevo123"

    def guia(self, gid):
        g = dict(self.creadas[-1] if not getattr(self, "editadas", None) else self.editadas[-1])
        g.update(_id=gid, createdAt="2026-10-29T21:00:00.000Z", numeroGuia="N-1")
        return g

    def actualizar(self, g):
        self.editadas = getattr(self, "editadas", []) + [g]

    def link(self, i):
        return f"https://transporteminero.mendoza.gov.ar/guiadownload/{i}"


def msg(uid, texto, mid=1):
    return {"message": {"message_id": mid, "from": {"id": uid, "first_name": "X"},
                        "chat": {"id": uid, "type": "private"}, "text": texto}}


def boton(uid, data):
    return {"callback_query": {"id": "q", "from": {"id": uid}, "data": data,
                               "message": {"chat": {"id": uid}, "message_id": 99}}}


class TestTelegram(unittest.TestCase):
    def test_boton_vencido_no_corta_el_flujo(self):
        from bot.telegram import Telegram
        tg = Telegram("x")
        def falla(*a, **k):
            raise RuntimeError("Telegram answerCallbackQuery: HTTP 400 query is too old")
        tg._llamar = falla
        self.assertIsNone(tg.responder_boton("q1"))

    def test_getupdates_reintenta_si_la_red_corta(self):
        """Un corte de red (ConnectionResetError) no debe tumbar la corrida: se reintenta."""
        import urllib.error
        from unittest import mock
        from bot.telegram import Telegram
        tg = Telegram("x")
        llamadas = []
        def corta_una_vez(metodo, **k):
            llamadas.append(metodo)
            if len(llamadas) == 1:
                raise urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))
            return [{"update_id": 1}]
        tg._llamar = corta_una_vez
        with mock.patch("bot.telegram.time.sleep"):
            self.assertEqual(tg.novedades(0), [{"update_id": 1}])
        self.assertEqual(len(llamadas), 2)

    def test_getupdates_se_rinde_tras_los_intentos(self):
        import urllib.error
        from unittest import mock
        from bot.telegram import Telegram
        tg = Telegram("x")
        tg._llamar = lambda metodo, **k: (_ for _ in ()).throw(urllib.error.URLError("caido"))
        with mock.patch("bot.telegram.time.sleep"), self.assertRaises(urllib.error.URLError):
            tg.novedades(0)


class TestPedidos(unittest.TestCase):
    def test_origen_y_destino(self):
        p = interpretar("Necesito guía de ripiera a godoy cruz porfa", FLOTA)
        self.assertEqual((p.origen, p.destino), ("lujan", "godoy_cruz"))

    def test_internos_y_tildes(self):
        p = interpretar("Guía a San Martín TR 21 batea 9", FLOTA)
        self.assertEqual((p.destino, p.tractor, p.batea), ("san_martin", "TR21", "BA09"))
        self.assertTrue(p.conjunto_explicito)

    def test_frettes(self):
        p = interpretar("guia de fretes a Tunuyan TR 14 batea 09", FLOTA)
        self.assertEqual((p.cantera, p.destino), ("frettes", "tunuyan"))
        self.assertIsNone(interpretar("guía a tunuyán", FLOTA).cantera)

    def test_patentes_directas_y_batea_de_baja(self):
        p = interpretar("guia a tunuyan AD291BF AF378DN", FLOTA)
        self.assertEqual((p.tractor, p.destino), ("TR21", "tunuyan"))
        self.assertTrue(p.avisos)

    def test_el_nombre_mas_largo_del_lugar_gana(self):
        """"planta lujan" no puede caer en la ripiera ni en la planta principal, que son pedazos
        del mismo texto (se vio probando con la flota real, 06/11)."""
        self.assertEqual(interpretar("guia a planta lujan TR21 BA15", FLOTA).destino, "planta_lujan")
        self.assertEqual(interpretar("guia a planta principal TR21 BA15", FLOTA).destino, "godoy_cruz")
        self.assertEqual(interpretar("guia a planta san martin TR21 BA15", FLOTA).destino, "san_martin")
        p = interpretar("guia de planta tunuyan a san martin TR21 BA15", FLOTA)
        self.assertEqual((p.origen, p.destino), ("tunuyan", "san_martin"))

    def test_san_juan_ya_no_es_un_lugar(self):
        """No se hacen viajes de aridos a otras provincias (Marcelo, 06/11)."""
        self.assertNotIn("san_juan", FLOTA["lugares"])
        self.assertIsNone(interpretar("guia a chimbas TR21 BA15", FLOTA).destino)

    def test_no_es_pedido(self):
        self.assertIsNone(interpretar("Km 123456 hs 4500", FLOTA))

    def test_vl11_sin_batea(self):
        p = interpretar("guia vl11 a tunuyan", FLOTA)
        self.assertTrue(p.conjunto_explicito)

    def test_cargar_flota_tolera_bom_en_env(self):
        """FLOTA_JSON con BOM (EF BB BF) no debe romper la carga: PowerShell lo agrega al pipear a gh."""
        import os
        from unittest import mock
        flota_con_bom = "﻿" + Path(__file__).resolve().parent.parent.joinpath(
            "datos", "flota.ejemplo.json").read_text(encoding="utf-8")
        with mock.patch.dict(os.environ, {"FLOTA_JSON": flota_con_bom}):
            from bot.pedidos import cargar_flota
            f = cargar_flota()
        self.assertIn("tractores", f)


class TestGuia(unittest.TestCase):
    def test_pisa_pesos_de_la_copia_con_6_ejes(self):
        c = {"tractor": "TR21", "tractor_dominio": "AD291BF", "ejes": 6, "batea": "BA15",
             "batea_dominio": "AC815JC", "origen_defecto": "lujan"}
        base, go, gd = G.buscar_plantillas(GUIAS, FLOTA, c, "lujan", "tunuyan")
        chofer = {"nombre": "Chofer Prueba", "dni": "90000003"}
        g = G.armar(base, go, gd, c, chofer, FLOTA, CARGAS, CAMIONES)
        self.assertEqual((g["tara"], g["pesoNeto"], g["peso"], g["cantidadEjes"]), (18, 27, 45, 6))
        self.assertEqual(g["_id"], "")
        self.assertNotIn("createdAt", g)
        self.assertEqual(g["destino"], "RN40 KM78")
        self.assertEqual(g["direccionOrigen"], "RN7 KM 1072")
        self.assertEqual((g["dni"], g["nombreApellido"]), ("90000003", "CHOFER PRUEBA"))
        # AD291BF está en Mis Camiones sin remolque: con BA15 va como terceros (el sistema rechaza el propio)
        self.assertEqual((g["camion"]["tipo"], g["camion"]["camionPropioId"]), ("contratado", ""))
        self.assertEqual(g["precinto"], "")
        self.assertEqual(G.validar(g, FLOTA, c, chofer), [])

    def test_corrige_departamento_arrastrado_de_la_copia(self):
        # Caso real 29/10: la última guía a San Martín tenía departamento "Godoy Cruz"
        mala = guia_previa("AF878MF", "LLM991", "RN7 KM 1072", "RN7 LATERAL SUR KM1002, 5, M5570 SAN MARTIN, MENDOZA.",
                           "Godoy Cruz", provinciaDestino="Mendoza")
        c = {"tractor": "TR20", "tractor_dominio": "AD031FG", "ejes": 5, "batea": "BA20",
             "batea_dominio": "AE933RF", "origen_defecto": "lujan"}
        lugar = FLOTA["lugares"]["san_martin"]
        base, go, gd = G.buscar_plantillas([mala], FLOTA, c, "lujan", "san_martin")
        self.assertIs(gd, mala)
        chofer = {"nombre": "Chofer Prueba", "dni": "90000003"}
        g = G.armar(base, go, gd, c, chofer, FLOTA, CARGAS, CAMIONES, lugar_destino=lugar)
        self.assertEqual((g["depto"], g["localidadDestino"], g["provinciaDestino"]),
                         ("San Martín", "San Martín", "Mendoza"))
        self.assertEqual(G.validar(g, FLOTA, c, chofer, lugar_destino=lugar), [])
        g["depto"] = "Godoy Cruz"
        self.assertTrue(any("departamento" in e for e in G.validar(g, FLOTA, c, chofer, lugar_destino=lugar)))

    def test_prefiere_plantilla_con_departamento_correcto(self):
        mala = guia_previa("AF878MF", "LLM991", "RN7 KM 1072", "RN7 LATERAL SUR KM1002", "Godoy Cruz",
                           createdAt="2026-10-29T15:00:00.000Z")
        buena = guia_previa("AD291BF", "AC815JC", "RN7 KM 1072", "RN7 LATERAL SUR KM1002", "San Martín",
                            createdAt="2026-10-20T15:00:00.000Z")
        c = {"tractor": "TR20", "tractor_dominio": "AD031FG"}
        _, _, gd = G.buscar_plantillas([mala, buena], FLOTA, c, "lujan", "san_martin")
        self.assertIs(gd, buena)

    def test_detecta_pesos_mal(self):
        c = {"tractor": "TR21", "tractor_dominio": "AD291BF", "ejes": 6, "batea": "BA15",
             "batea_dominio": "AC815JC"}
        g = G.armar(GUIAS[0], GUIAS[0], GUIAS[0], c, {"nombre": "A", "dni": "1"}, FLOTA, CARGAS, CAMIONES)
        g["tara"], g["pesoNeto"], g["peso"] = 17, 25, 42
        self.assertTrue(any("Tara" in e for e in G.validar(g, FLOTA, c, {"nombre": "A", "dni": "1"})))


class TestFlujo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.estado = Estado(Path(self.tmp.name) / "estado.json")
        self.tg, self.sis = FakeTG(), FakeSistema()
        self.bot = Bot(self.tg, self.sis, FLOTA, self.estado, ADMIN, emitir=True)

    def tearDown(self):
        self.tmp.cleanup()

    def pedir(self, uid, texto, mid=1, chat=None):
        """Manda el pedido y, si el bot pide confirmación, toca "Sí, es así" (como haría el chofer)."""
        u = msg(uid, texto, mid)
        if chat:
            u["message"]["chat"] = {"id": chat, "type": "supergroup"}
        self.bot.procesar(u)
        clave = f"{chat or uid}:{mid}"
        if self.estado.d["pedidos"].get(clave, {}).get("estado") == "confirmar":
            self.bot.procesar(boton(uid, f"si:{clave}"))

    def alta(self, dni="90000001"):
        self.bot.procesar(msg(CHOFER, f"/alta {dni}"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))

    def test_sin_alta_no_pide(self):
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.assertIn("/alta", self.tg.a(CHOFER)[-1]["texto"])
        self.assertEqual(self.sis.creadas, [])

    def test_conjunto_habitual_se_confirma_y_emite(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "Guía a Tunuyán porfa", 5))
        self.assertIn("¿Con qué batea va el TR20?", self.tg.a(CHOFER)[-1]["texto"])
        self.assertEqual(self.sis.creadas, [])
        self.bot.procesar(msg(CHOFER, "BA20", 6))
        pregunta = self.tg.a(CHOFER)[-1]
        self.assertIn("TR20 (AD031FG) con BA20 (AE933RF)", pregunta["texto"])
        self.assertIn("Chofer: CHOFER EJEMPLO 1 (DNI 90000001)", pregunta["texto"])
        self.assertEqual(self.sis.creadas, [])
        self.bot.procesar(boton(CHOFER, f"si:{CHOFER}:5"))
        self.assertEqual(len(self.sis.creadas), 1)
        g = self.sis.creadas[0]
        self.assertEqual((g["dominio"], g["camion"]["patenteAcoplado"], g["tara"]), ("AD031FG", "AE933RF", 17))
        self.assertEqual(g["nombreApellido"], "CHOFER EJEMPLO UNO COMPLETO")  # nombre completo de guías previas
        self.assertIn("guiadownload/nuevo123", self.tg.a(CHOFER)[-1]["texto"])

    def test_sin_tope_diario_la_guia_16_sale_y_avisa_una_sola_vez(self):
        # 02/12/2026: Marcelo pidió sacar el tope de 15 guías por día; "con un aviso basta".
        from bot.flujo import hoy_art
        self.estado.d["emitidas"] = {"fecha": hoy_art(), "n": 15}
        self.alta("90000003")
        self.pedir(CHOFER, "guia a san martin TR21 BA15")
        self.assertEqual(len(self.sis.creadas), 1)  # sale igual, sin preguntar
        avisos = [m for m in self.tg.a(ADMIN) if m["texto"].startswith("📊")]
        self.assertEqual(len(avisos), 1)
        self.assertIn("16", avisos[0]["texto"])
        self.assertIn("no hay tope", avisos[0]["texto"])

    def test_la_guia_17_ya_no_vuelve_a_avisar(self):
        from bot.flujo import hoy_art
        self.estado.d["emitidas"] = {"fecha": hoy_art(), "n": 16}
        self.alta("90000003")
        self.pedir(CHOFER, "guia a san martin TR21 BA15")
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertEqual([m for m in self.tg.a(ADMIN) if m["texto"].startswith("📊")], [])

    def test_conjunto_explicito_emite_directo(self):
        self.alta("90000003")
        self.pedir(CHOFER, "guia a san martin TR21 BA15")
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertEqual(self.sis.creadas[0]["cantidadEjes"], 6)

    def test_frettes_no_emite(self):
        self.alta()
        self.pedir(CHOFER, "guia de fretes a Tunuyan TR 14 batea 09")
        self.assertEqual(self.sis.creadas, [])
        self.assertIn("LEE010 - LLM991 - 5 EJES - CHOFER EJEMPLO 1 - 90000001 - PLANTA TUNUYÁN", self.tg.a(ADMIN)[-1]["texto"])
        self.assertIn("Marcelo", self.tg.a(CHOFER)[-1]["texto"])  # Frettes todavía no se conectó

    def test_frettes_confirma_conjunto_y_manda_link_whatsapp(self):
        self.bot.flota = dict(FLOTA, canteras={"frettes": dict(FLOTA["canteras"]["frettes"],
                                                               whatsapp="+54 9 261 555-1234")})
        self.alta()
        self.bot.procesar(msg(CHOFER, "voy a buscar de fretes a tunuyan", 8))
        self.assertIn("¿Con qué batea va el TR20?", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(msg(CHOFER, "ba 20", 9))
        pregunta = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("cantera de Frettes", pregunta)
        self.bot.procesar(boton(CHOFER, f"si:{CHOFER}:8"))
        al_chofer = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("https://wa.me/5492615551234?text=", al_chofer)
        self.assertIn("AD031FG%20-%20AE933RF", al_chofer)
        self.assertEqual(self.sis.creadas, [])

    def test_frettes_se_conecta_y_su_respuesta_llega_al_chofer(self):
        FRETTES = 3000
        self.bot.procesar(msg(FRETTES, "/alta 30-71234567-1 FRETTES S.A."))
        self.assertNotIn("frettes", self.estado.d["canteras"])  # falta que Marcelo apruebe
        self.bot.procesar(boton(FRETTES, f"cant_ok:{FRETTES}"))  # Frettes no puede aprobarse solo
        self.assertNotIn("frettes", self.estado.d["canteras"])
        self.bot.procesar(boton(ADMIN, f"cant_ok:{FRETTES}"))
        self.assertEqual(self.estado.d["canteras"]["frettes"]["uid"], FRETTES)
        self.assertEqual(self.estado.d["canteras"]["frettes"]["razon_social"], "FRETTES S.A.")

        self.alta()
        self.pedir(CHOFER, "guia de fretes a tunuyan TR14 BA09", 9)
        self.assertIn("LEE010 - LLM991", self.tg.a(FRETTES)[-1]["texto"])
        pedido = self.estado.d["pedidos"][f"{CHOFER}:9"]
        respuesta = msg(FRETTES, "https://transporteminero.mendoza.gov.ar/guiadownload/abc", 40)
        respuesta["message"]["reply_to_message"] = {"message_id": pedido["cantera_msg"]}
        self.bot.procesar(respuesta)
        self.assertIn((FRETTES, 40, CHOFER, 9), self.tg.copiados)
        self.assertEqual(pedido["estado"], "cantera_respondio")

    def test_marcelo_prueba_solo_como_chofer_y_como_frettes(self):
        self.bot.procesar(msg(ADMIN, "/alta 90000001"))
        self.bot.procesar(msg(ADMIN, "/alta 30712345671 Frettes SA"))
        self.pedir(ADMIN, "guia de fretes a tunuyan TR14 BA09", 11)
        pedido = self.estado.d["pedidos"][f"{ADMIN}:11"]
        self.assertIn("LEE010 - LLM991", next(m["texto"] for m in self.tg.a(ADMIN) if "cantera:" in m["texto"]))
        respuesta = msg(ADMIN, "https://transporteminero.mendoza.gov.ar/guiadownload/xyz", 12)
        respuesta["message"]["reply_to_message"] = {"message_id": pedido["cantera_msg"]}
        self.bot.procesar(respuesta)
        self.assertEqual(pedido["estado"], "cantera_respondio")
        # Un mensaje suelto de Marcelo sigue siendo un pedido, no una respuesta de Frettes
        self.pedir(ADMIN, "guia a san martin TR21 BA15", 13)
        self.assertEqual(len(self.sis.creadas), 1)

    def test_grupo(self):
        GRUPO = -100
        def en_grupo(uid, texto, mid):
            u = msg(uid, texto, mid)
            u["message"]["chat"] = {"id": GRUPO, "type": "supergroup"}
            return u
        self.alta("90000003")
        self.bot.procesar(en_grupo(CHOFER, "guia a san martin TR21 BA15", 20))
        self.assertEqual(self.sis.creadas, [])  # grupo no autorizado
        self.bot.procesar(en_grupo(CHOFER, "/grupo", 21))
        self.assertNotIn(GRUPO, self.estado.d["grupos"])  # solo Marcelo lo autoriza
        self.bot.procesar(en_grupo(ADMIN, "/grupo", 22))
        n = len(self.tg.a(GRUPO))
        self.bot.procesar(en_grupo(CHOFER, "Km 123456 hs 4500 a San Martín", 23))
        self.bot.procesar(en_grupo(4444, "guia a tunuyan", 24))  # sin alta
        self.assertEqual(len(self.tg.a(GRUPO)), n)  # la charla del grupo no se contesta
        self.bot.procesar(en_grupo(CHOFER, "guia a san martin TR21 BA15", 25))
        self.assertEqual(self.sis.creadas, [])  # primero confirma en el grupo
        self.bot.procesar(boton(4444, f"si:{GRUPO}:25"))  # otro del grupo no puede confirmar
        self.assertEqual(self.sis.creadas, [])
        self.bot.procesar(boton(CHOFER, f"si:{GRUPO}:25"))
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertIn("guiadownload", self.tg.a(GRUPO)[-1]["texto"])

    def test_alta_con_cuil_y_cuit_invalido(self):
        self.bot.procesar(msg(CHOFER, "/alta 20-90000001-5"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "90000001")
        self.bot.procesar(msg(4444, "/alta 30-71234567-2 FRETTES S.A."))
        self.assertIn("no es válido", self.tg.a(4444)[-1]["texto"])
        self.bot.procesar(msg(4444, "/alta 30712345671"))  # CUIT sin razón social
        self.assertIn("razón social", self.tg.a(4444)[-1]["texto"])

    def test_ripiera_nueva_se_da_de_alta_y_los_choferes_la_nombran(self):
        RIPIERA = 6000
        self.bot.procesar(msg(RIPIERA, "/alta 30-70000002-4 ARIDOS LA TOSQUERA S.R.L."))
        self.assertIn("cantera nueva", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(boton(ADMIN, f"cant_ok:{RIPIERA}"))
        self.alta()
        self.pedir(CHOFER, "guia de la tosquera a san martin TR20 BA20", 50)
        pedido_a_ripiera = self.tg.a(RIPIERA)[-1]["texto"]
        self.assertIn("AD031FG - AE933RF - 5 EJES", pedido_a_ripiera)
        self.assertIn("CUIT 30-68164173-0", pedido_a_ripiera)
        self.assertEqual(self.sis.creadas, [])

    def test_ripiera_con_nombre_de_lugar_no_pisa_los_destinos(self):
        self.bot.procesar(msg(ADMIN, "/alta 30-70000002-4 ARIDOS SAN MARTIN TORRES S.A."))
        self.assertEqual(self.estado.d["canteras"]["torres"]["alias"], ["torres"])
        self.alta("90000003")
        self.pedir(CHOFER, "guia a san martin TR21 BA15")
        self.assertEqual(len(self.sis.creadas), 1)  # guía propia, no pedido a la ripiera

    def test_prueba_muestra_cada_paso(self):
        self.sis.version = lambda: {"version": "2026.10.06"}
        self.bot.procesar(msg(ADMIN, "/prueba"))
        texto = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("✅ Guías: 3 leídas", texto)
        self.assertIn("✅ Mis Camiones: 2 registrados", texto)
        self.assertIn("6 ejes: 32 tn", texto)

    def test_ensayo_crea_una_guia_diferida_y_despues_la_edita(self):
        self.bot.ensayo, self.bot.diferido_min = True, 60
        self.alta("90000003")
        self.pedir(CHOFER, "guia a san martin TR21 BA15", 80)
        self.assertEqual(len(self.sis.creadas), 1)
        primera = self.sis.creadas[0]
        mov = datetime.fromisoformat(primera["diaMovimiento"].replace("Z", "+00:00"))
        self.assertGreater(mov - datetime.now(timezone.utc), timedelta(minutes=55))  # movimiento diferido
        self.assertEqual(self.estado.d["guia_ensayo"], "nuevo123")
        self.assertIn("Se CREÓ la guía de prueba", self.tg.a(CHOFER)[-1]["texto"])
        self.assertEqual(self.estado.emitidas_hoy(), 0)  # el ensayo no suma al tope

        self.pedir(CHOFER, "guia a tunuyan TR20 BA20 dni 90000001", 81)
        self.assertEqual(len(self.sis.creadas), 1)  # no crea otra
        editada = self.sis.editadas[-1]
        self.assertEqual((editada["_id"], editada["numeroGuia"]), ("nuevo123", "N-1"))
        self.assertEqual((editada["dominio"], editada["dni"], editada["depto"]), ("AD031FG", "90000001", "Tunuyán"))
        self.assertIn("Se EDITÓ la guía de prueba", self.tg.a(CHOFER)[-1]["texto"])

    def test_respuesta_completa_a_pedido_abierto_emite_directo(self):
        # Caso real 29/10: "guía a San Martín" → bot pregunta conjunto → "TR23 BA22 - 6 EJES - MARTINEZ - SAN MARTIN"
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guía a San Martín", 90))
        self.bot.procesar(msg(CHOFER, "TR21 BA15 - 6 EJES - EJEMPLO 5 - 90000005 - SAN MARTIN", 91))
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertEqual((self.sis.creadas[0]["dni"], self.sis.creadas[0]["dominio"]), ("90000005", "AD291BF"))

    def test_sin_mis_camiones_sale_como_terceros(self):
        # TR14 (LEE010) no está en Mis Camiones: antes quedaba "a mano", ahora va como contratado
        self.alta("90000003")
        self.pedir(CHOFER, "guia a tunuyan TR14 BA14", 100)
        g = self.sis.creadas[0]
        self.assertEqual((g["camion"]["tipo"], g["camion"]["camionPropioId"]), ("contratado", ""))
        self.assertEqual((g["dominio"], g["camion"]["patenteAcoplado"]), ("LEE010", "AB108XC"))
        self.assertIn("terceros", self.tg.a(CHOFER)[-1]["texto"])

    def test_chofer_con_dos_tractores_elige_y_la_batea_sale_del_conjunto(self):
        self.alta("90000004")  # en la planilla maneja TR14 y TR18
        self.bot.procesar(msg(CHOFER, "guia a tunuyan", 101))
        self.assertIn("TR14 o TR18", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(msg(CHOFER, "TR18", 102))
        self.assertIn("¿Con qué batea va el TR18?", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(msg(CHOFER, "BA14", 103))
        self.assertIn("TR18 (AB042SY) con BA14 (AB108XC)", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(boton(CHOFER, f"si:{CHOFER}:101"))
        self.assertEqual(self.sis.creadas[0]["dominio"], "AB042SY")

    def test_vl11_pesa_7_7_14(self):
        self.alta("90000007")
        self.pedir(CHOFER, "guia a tunuyan VL11", 103)
        g = self.sis.creadas[0]
        self.assertEqual((g["cantidadEjes"], g["tara"], g["pesoNeto"], g["peso"]), (2, 7, 7, 14))

    def test_actualizar_propios_por_telegram(self):
        self.bot.procesar(msg(ADMIN, "/batea BA23 AB123CD"))
        self.assertIn("¿Cuántos ejes tiene la batea BA23?", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(boton(ADMIN, "ejes:3"))
        self.bot.procesar(msg(ADMIN, "/conjunto TR18 90000006"))
        self.assertIn("Chofer del tractor: TR18 (AB042SY) · 2 ejes", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/baja AB108XC"))
        self.bot.procesar(msg(ADMIN, "/tractor TR40 AC999ZZ 6"))
        f = self.bot.flota
        self.assertEqual(f["bateas"]["BA23"], "AB123CD")
        self.assertEqual((f["tractores"]["TR18"].get("batea"), f["tractores"]["TR18"]["chofer"]), (None, "90000006"))
        self.assertNotIn("BA14", f["bateas"])
        self.assertIn("AB108XC", f["bateas_de_baja"])
        # "6" es el total con batea: el tractor tiene 3; sin batea todavía, el conjunto suma 3
        self.assertEqual((f["tractores"]["TR40"]["dominio"], f["tractores"]["TR40"]["ejes_tractor"]), ("AC999ZZ", 3))
        self.assertIn("Tractor agregado: TR40 (AC999ZZ) · 3 ejes (+3 de la batea = 6) · sin chofer",
                      self.tg.a(ADMIN)[-1]["texto"])
        # Los cambios quedan en el estado: otra corrida del bot los ve igual
        otro = Bot(self.tg, self.sis, FLOTA, self.estado, ADMIN)
        self.assertEqual(otro.flota["tractores"]["TR18"]["chofer"], "90000006")
        self.bot.procesar(msg(CHOFER, "/batea BA24 AB124CD"))  # un chofer no puede
        self.bot.procesar(boton(CHOFER, "ejes:3"))
        self.assertNotIn("BA24", self.bot.flota["bateas"])

    def test_prueba_real_emite_directo_y_manda_el_pdf(self):
        self.bot.emitir = False  # aunque el bot esté en modo prueba, /prueba <pedido> es real
        self.bot.procesar(msg(ADMIN, "/prueba guía a Tunuyán TR32 BA14 dni 90000003", 110))
        self.assertEqual(len(self.sis.creadas), 1)  # sin confirmaciones
        aviso = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Guía emitida", aviso)
        self.assertIn("TR32 (AF878MF) – BA14 (AB108XC)", aviso)
        self.assertIn((ADMIN, "https://transporteminero.mendoza.gov.ar/guiadownload/nuevo123"), self.tg.documentos)

    def test_prueba_sin_pedido_muestra_cada_tractor(self):
        self.sis.version = lambda: {"version": "x"}
        self.bot.procesar(msg(ADMIN, "/prueba"))
        texto = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("TR20 AD031FG: propio solo con BA20; con otra batea, terceros", texto)
        self.assertIn("TR21 AD291BF: terceros (registrado sin batea)", texto)
        self.assertIn("TR14 LEE010: terceros", texto)

    def test_chofer_que_pide_con_su_conjunto_sale_directo(self):
        self.alta("90000001")  # en la flota de ejemplo el TR20 es de este chofer
        self.bot.procesar(msg(CHOFER, "guía a San Martín TR20 BA20", 120))
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertEqual(self.sis.creadas[0]["dni"], "90000001")

    def test_chofer_con_tractor_de_otro_confirma(self):
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guía a San Martín TR20 BA20", 121))  # TR20 es de 90000001
        self.assertEqual(self.sis.creadas, [])
        self.assertIn("suele ir con", self.tg.a(CHOFER)[-1]["texto"])

    def test_alta_con_dni_desconocido_avisa_y_se_agrega_con_chofer(self):
        self.bot.procesar(msg(CHOFER, "/alta 33.111.222"))
        # La respuesta es la misma que con un DNI conocido: no delata quién está en la lista.
        self.assertIn("Marcelo tiene que aprobar tu alta", self.tg.a(CHOFER)[-1]["texto"])
        self.assertIn("DNI 33111222", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/chofer 33.111.222 Juan Perez"))
        self.assertIn({"nombre": "JUAN PEREZ", "dni": "33111222"}, self.bot.flota["choferes"])
        self.bot.procesar(msg(CHOFER, "/alta 33111222"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "33111222")

    def test_boton_ajeno_no_hace_nada(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia a tunuyan", 30))
        self.bot.procesar(msg(CHOFER, "BA20", 31))
        self.bot.procesar(boton(5555, f"si:{CHOFER}:30"))
        self.assertEqual(self.sis.creadas, [])
        self.assertEqual(self.estado.d["pedidos"][f"{CHOFER}:30"]["estado"], "confirmar")

    def test_destino_sin_guia_previa_va_a_mano(self):
        self.alta("90000003")
        self.pedir(CHOFER, "guia a godoy cruz TR21 BA15")
        self.assertEqual(self.sis.creadas, [])
        self.assertIn("a mano", self.tg.a(ADMIN)[-1]["texto"])

    def test_modo_prueba_no_guarda(self):
        self.bot.emitir = False
        self.alta("90000003")
        self.pedir(CHOFER, "guia a san martin TR21 BA15")
        self.assertEqual(self.sis.creadas, [])
        self.assertIn("MODO PRUEBA", self.tg.a(ADMIN)[-1]["texto"])

    def test_pausa_consulta_y_admin_aprueba(self):
        self.alta("90000003")
        self.bot.procesar(msg(ADMIN, "/pausa"))
        self.pedir(CHOFER, "guia a san martin TR21 BA15", 7)
        self.assertEqual(self.sis.creadas, [])
        self.bot.procesar(boton(ADMIN, f"emitir:{CHOFER}:7"))
        self.assertEqual(len(self.sis.creadas), 1)

    def test_chofer_no_puede_aprobar_por_admin(self):
        self.alta("90000003")
        self.bot.procesar(msg(ADMIN, "/pausa"))
        self.pedir(CHOFER, "guia a san martin TR21 BA15", 7)
        self.bot.procesar(boton(CHOFER, f"emitir:{CHOFER}:7"))
        self.assertEqual(self.sis.creadas, [])

    def test_otro_conjunto_por_texto(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia a tunuyan", 3))
        self.bot.procesar(boton(CHOFER, f"conj:{CHOFER}:3"))
        self.bot.procesar(msg(CHOFER, "TR21 BA15", 4))
        self.assertEqual(self.sis.creadas, [])  # el conjunto nuevo se vuelve a confirmar
        self.assertIn("TR21 (AD291BF)", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(boton(CHOFER, f"si:{CHOFER}:3"))
        self.assertEqual(self.sis.creadas[0]["dominio"], "AD291BF")

    def test_pedido_completo_se_emite_sin_preguntar_y_manda_resumen(self):
        # Caso real 29/10: "guia para TUNUYAN TR14 BA14 5 EJES TORRES" trae chofer, conjunto y destino
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guia para TUNUYAN TR21 BA15 6 EJES dni 90000005", 70))
        self.assertEqual(len(self.sis.creadas), 1)
        self.assertEqual(self.sis.creadas[0]["dni"], "90000005")
        aviso = self.tg.a(CHOFER)[-1]["texto"]
        for dato in ("Guía emitida", "CHOFER EJEMPLO 5", "TR21 (AD291BF)", "Tunuyán", "guiadownload/nuevo123"):
            self.assertIn(dato, aviso)

    def test_la_copia_de_marcelo_trae_el_pdf(self):
        # Caso real 05/11: los choferes recibían el PDF, pero la copia de Marcelo llegaba sin PDF.
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guia para TUNUYAN TR21 BA15 6 EJES dni 90000005", 70))
        url = "https://transporteminero.mendoza.gov.ar/guiadownload/nuevo123"
        self.assertEqual(self.tg.documentos, [(CHOFER, url)])
        self.assertIn((CHOFER, 900, ADMIN, None), self.tg.copiados)
        self.assertTrue(self.estado.d["pedidos"][f"{CHOFER}:70"]["pdf_admin"])
        self.assertIn("Guía emitida", self.tg.a(ADMIN)[-1]["texto"])

    def test_caso_real_29_10_conjunto_de_otro_chofer(self):
        # La cuenta es de un chofer (EJEMPLO 3) y pide con TR20-BA20, el conjunto habitual de EJEMPLO 1:
        # no se emite sin confirmar, avisa de quién es el conjunto y ofrece cambiarlo con un toque.
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guía a San Martín TR20 BA20", 60))
        self.assertEqual(self.sis.creadas, [])
        pregunta = self.tg.a(CHOFER)[-1]
        self.assertIn("Chofer: CHOFER EJEMPLO 3 (DNI 90000003)", pregunta["texto"])
        self.assertIn("suele ir con Chofer Ejemplo 1", pregunta["texto"])
        self.assertTrue(pregunta["texto"].startswith("Hola X!"))  # saluda a quien escribe (first_name), no al chofer
        self.assertIn(("👤 Va Chofer Ejemplo 1", f"va90000001:{CHOFER}:60"), [b for fila in pregunta["botones"] for b in fila])
        self.bot.procesar(boton(CHOFER, f"va90000001:{CHOFER}:60"))
        self.assertEqual(self.sis.creadas[0]["dni"], "90000001")

    def test_chofer_nombrado_en_el_pedido(self):
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guia para San Martin TR20 BA20 5 EJES EJEMPLO 1", 61))
        self.assertIn("CHOFER EJEMPLO 3", self.tg.a(CHOFER)[-1]["texto"])  # "ejemplo" coincide con todos: no elige
        self.bot.procesar(msg(CHOFER, "guia a tunuyan TR21 BA15", 62))  # sin chofer: confirma
        self.assertIn("Chofer: CHOFER EJEMPLO 3 (DNI 90000003)", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(boton(CHOFER, f"chofer:{CHOFER}:62"))
        self.bot.procesar(msg(CHOFER, "90000007", 63))
        self.assertIn("Chofer: CHOFER EJEMPLO 7 (DNI 90000007)", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(boton(CHOFER, f"si:{CHOFER}:62"))
        self.assertEqual(self.sis.creadas[0]["dni"], "90000007")

    def test_colgado_emitiendo_no_se_reintenta(self):
        self.estado.d["pedidos"]["k"] = {"estado": "emitiendo", "nombre": "X", "texto": "t",
                                         "creado": datetime.now(G.ART).isoformat()}
        self.bot.revisar_colgados()
        self.assertEqual(self.estado.d["pedidos"]["k"]["estado"], "revisar")

    # --- destino particular ---

    def test_destino_libre_pide_departamento_si_falta(self):
        """Dirección vaga (sin depto ni CP): el bot pregunta el departamento."""
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR20 BA20", 70))
        clave = f"{CHOFER}:70"
        # El bot pregunta el destino con botones; uno de ellos es "Destino particular"
        botones_dest = self.tg.a(CHOFER)[-1]["botones"]
        etiquetas = [b[0] for fila in botones_dest for b in fila]
        self.assertIn("📍 Destino particular", etiquetas)
        # El chofer escribe una dirección vaga, sin departamento
        self.bot.procesar(msg(CHOFER, "calle milagros y mariani 123", 71))
        p = self.estado.d["pedidos"][clave]
        self.assertEqual(p["estado"], "esperando_depto")
        ultimo = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("CALLE MILAGROS Y MARIANI 123", ultimo)
        self.assertIn("departamento", ultimo.lower())
        # Los botones de departamento deben estar presentes
        botones_depto = self.tg.a(CHOFER)[-1]["botones"]
        etiq_depto = [b[0] for fila in botones_depto for b in fila]
        self.assertIn("Guaymallén", etiq_depto)

    def test_destino_libre_completo_auto_emite(self):
        """Destino particular con dirección + departamento completos: se emite automáticamente."""
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR20 BA20", 72))
        clave = f"{CHOFER}:72"
        self.bot.procesar(msg(CHOFER, "calle milagros y mariani, guaymallen", 73))
        p = self.estado.d["pedidos"][clave]
        self.assertEqual(p["destino"], "#libre")
        self.assertEqual(p["destino_libre"]["depto"], "Guaymallén")
        if p["estado"] == "confirmar":
            self.bot.procesar(boton(CHOFER, f"si:{clave}"))
        p = self.estado.d["pedidos"][clave]
        self.assertEqual(p["estado"], "emitida")
        self.assertEqual(len(self.sis.creadas), 1)
        g = self.sis.creadas[0]
        self.assertEqual(g["depto"], "Guaymallén")
        self.assertIn("CALLE MILAGROS Y MARIANI", g["destino"])

    def test_boton_destino_particular_reinicia_captura(self):
        """El botón 'Destino particular' pone el pedido en modo captura de dirección libre."""
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR20 BA20", 74))
        clave = f"{CHOFER}:74"
        self.bot.procesar(boton(CHOFER, f"libre_dest:{clave}"))
        p = self.estado.d["pedidos"][clave]
        self.assertEqual(p["estado"], "esperando_destino")
        self.assertIsNone(p["destino"])
        self.assertIsNone(p.get("destino_libre"))
        self.assertIn("particular", self.tg.a(CHOFER)[-1]["texto"].lower())

    def test_destino_libre_con_depto_en_texto_no_pregunta(self):
        """Si la dirección ya tiene el departamento (ej. GUAYMALLEN), va directo a confirmación."""
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR20 BA20", 80))
        clave = f"{CHOFER}:80"
        # El chofer escribe la dirección con el departamento incluido
        self.bot.procesar(msg(CHOFER, "calle milagros y mariani, m5527, guaymallen", 81))
        p = self.estado.d["pedidos"][clave]
        # NO debe preguntar por departamento: debe ir directo a "confirmar" o "a_mano"
        self.assertNotEqual(p["estado"], "esperando_depto")
        self.assertEqual(p["destino"], "#libre")
        self.assertEqual(p["destino_libre"]["depto"], "Guaymallén")

    def test_destino_libre_en_un_solo_mensaje(self):
        """'VL11 2 EJES ALOISE DESTINO CALLE MILAGROS Y MARIANI, M5527, GUAYMALLEN' → emite en 1 paso."""
        self.alta("90000001")
        self.bot.procesar(msg(CHOFER,
                              "vl11 2 ejes aloise destino calle milagros y mariani, m5527, guaymallen", 82))
        clave = f"{CHOFER}:82"
        p = self.estado.d["pedidos"][clave]
        # Debe haber captado el destino libre directamente, sin pasar por "esperando_destino"
        self.assertEqual(p.get("destino"), "#libre")
        self.assertIsNotNone(p.get("destino_libre"))
        self.assertEqual(p["destino_libre"]["depto"], "Guaymallén")
        self.assertIn("CALLE MILAGROS Y MARIANI", p["destino_libre"]["direccion"])
        # Confirmar y verificar que se emite automáticamente (dirección completa)
        if p["estado"] == "confirmar":
            self.bot.procesar(boton(CHOFER, f"si:{clave}"))
        p = self.estado.d["pedidos"][clave]
        self.assertEqual(p["estado"], "emitida")
        self.assertEqual(len(self.sis.creadas), 1)
        g = self.sis.creadas[0]
        self.assertEqual(g["depto"], "Guaymallén")
        self.assertIn("CALLE MILAGROS Y MARIANI", g["destino"])
        # Admin recibe el resumen con botón para guardar el destino
        msgs_admin = [m for m in self.tg.a(ADMIN)
                      if m.get("botones") and "guardar_libre" in str(m["botones"])]
        self.assertTrue(msgs_admin)

    def test_origen_palabra_clave_usa_lugar(self):
        """'ORIGEN lujan' identifica el origen como lugar predefinido."""
        p = interpretar("guia origen lujan a godoy cruz TR20", FLOTA)
        self.assertEqual(p.origen, "lujan")
        self.assertEqual(p.destino, "godoy_cruz")

    def test_origen_libre_captura_texto(self):
        """'ORIGEN calle xyz 999' sin coincidir con lugar conocido → origen_libre_texto."""
        p = interpretar("GUIA ORIGEN calle xyz 999 DESTINO avenida abc 888 TR20 BA20", FLOTA)
        self.assertEqual(p.origen_libre_texto, "CALLE XYZ 999")
        self.assertIsNotNone(p.destino_libre_texto)

    def test_boton_guardar_libre_crea_lugar(self):
        """El botón 'Guardar como destino fijo' crea un lugar predefinido a partir del destino libre."""
        self.alta("90000001")
        self.bot.procesar(msg(CHOFER,
                              "vl11 2 ejes aloise destino calle nueva 123, guaymallen", 85))
        clave = f"{CHOFER}:85"
        p = self.estado.d["pedidos"][clave]
        if p["estado"] == "confirmar":
            self.bot.procesar(boton(CHOFER, f"si:{clave}"))
        p = self.estado.d["pedidos"][clave]
        self.assertEqual(p["estado"], "emitida")
        # Buscar el mensaje admin con el botón guardar_libre
        msgs_con_boton = [m for m in self.tg.a(ADMIN)
                          if m.get("botones") and "guardar_libre" in str(m["botones"])]
        self.assertTrue(msgs_con_boton)
        # Presionar el botón
        self.bot.procesar(boton(ADMIN, f"guardar_libre:{clave}"))
        # El bot debe confirmar que guardó el lugar (mensaje de /direcciones)
        confirmacion = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("✅", confirmacion)
        self.assertIn("Guaymallén", confirmacion)

    def test_destino_libre_no_aparece_en_slash_direcciones(self):
        """La entrada temporal #libre no debe mostrarse en /direcciones."""
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR20 BA20", 75))
        clave = f"{CHOFER}:75"
        self.bot.procesar(msg(CHOFER, "calle milagros y mariani", 76))
        self.bot.procesar(boton(CHOFER, f"depto=Capital:{clave}"))
        # Pedir /direcciones: no debe incluir "#libre"
        self.bot.procesar(msg(CHOFER, "/direcciones"))
        texto_dir = self.tg.a(CHOFER)[-1]["texto"]
        self.assertNotIn("#libre", texto_dir)
        self.assertNotIn("CALLE MILAGROS", texto_dir)


if __name__ == "__main__":
    unittest.main()


class TestSeguridadYEstado(unittest.TestCase):
    setUp, tearDown, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.alta

    def test_el_alta_no_delata_que_dni_esta_en_la_lista(self):
        self.bot.procesar(msg(CHOFER, "/alta 90000001"))       # DNI que existe
        conocido = self.tg.a(CHOFER)[-1]["texto"]
        self.bot.procesar(msg(4444, "/alta 11222333"))          # DNI que no existe
        self.assertEqual(self.tg.a(4444)[-1]["texto"], conocido)

    def test_tope_de_avisos_de_alta_por_persona_y_dia(self):
        for i in range(8):
            self.bot.procesar(msg(4444, f"/alta 1122233{i}"))
        avisos = [m for m in self.tg.a(ADMIN) if "quiso darse de alta" in m["texto"]]
        self.assertEqual(len(avisos), 5)
        self.assertEqual(len(self.tg.a(4444)), 8)  # al que escribe se le contesta siempre

    def test_tope_de_mejoras_por_persona_y_dia(self):
        self.alta()
        for i in range(12):
            self.bot.procesar(msg(CHOFER, f"/mejora cambio numero {i}"))
        ultima = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("ya mandaste varios pedidos de cambio", ultima)

    def test_podar_borra_los_viejos_y_deja_la_ultima_batea_de_cada_tractor(self):
        viejo = (datetime.now(G.ART) - timedelta(days=200)).isoformat()
        self.estado.d["pedidos"] = {
            "a": {"creado": viejo, "estado": "emitida", "tractor": "TR21", "batea": "BA15"},
            "b": {"creado": viejo, "estado": "cancelado", "tractor": "TR21"},
            "c": {"creado": datetime.now(G.ART).isoformat(), "estado": "nuevo", "tractor": "TR20"},
        }
        self.assertEqual(self.estado.podar(), 1)
        self.assertEqual(sorted(self.estado.d["pedidos"]), ["a", "c"])


class TestPreguntarEjes(unittest.TestCase):
    """Los ejes nunca se asumen: de ellos salen la tara, el neto y el bruto de la guía."""
    setUp, tearDown = TestFlujo.setUp, TestFlujo.tearDown

    def test_batea_sin_ejes_pregunta_y_el_boton_la_carga(self):
        self.bot.procesar(msg(ADMIN, "/batea BA26 AE336VK"))
        pregunta = self.tg.a(ADMIN)[-1]
        self.assertIn("¿Cuántos ejes tiene la batea BA26?", pregunta["texto"])
        self.assertEqual([d for fila in pregunta["botones"] for _, d in fila], ["ejes:2", "ejes:3", "ejes:4"])
        self.assertNotIn("BA26", self.bot.flota["bateas"])  # no se guarda nada hasta saber los ejes
        self.bot.procesar(boton(ADMIN, "ejes:2"))
        self.assertEqual(self.bot.flota["bateas"]["BA26"], "AE336VK")
        self.assertEqual(self.bot.flota["ejes_bateas"]["BA26"], 2)
        self.assertIn("cargada, 2 ejes", self.tg.a(ADMIN)[-1]["texto"])

    def test_los_ejes_tambien_se_escriben(self):
        self.bot.procesar(msg(ADMIN, "/batea BA26 AE336VK"))
        self.bot.procesar(msg(ADMIN, "4"))
        self.assertEqual(self.bot.flota["ejes_bateas"]["BA26"], 4)

    def test_tractor_sin_ejes_pregunta(self):
        self.bot.procesar(msg(ADMIN, "/tractor TR45 AE336VK"))
        pregunta = self.tg.a(ADMIN)[-1]
        self.assertIn("¿Cuántos ejes tiene el tractor TR45, sin la batea?", pregunta["texto"])
        self.assertEqual([d for fila in pregunta["botones"] for _, d in fila], ["ejes:2", "ejes:3"])
        self.assertNotIn("TR45", self.bot.flota["tractores"])
        self.bot.procesar(boton(ADMIN, "ejes:3"))
        self.assertEqual(self.bot.flota["tractores"]["TR45"]["ejes_tractor"], 3)

    def test_el_pedido_de_ejes_no_pisa_un_pedido_de_guia(self):
        self.bot.procesar(msg(ADMIN, "/batea BA26 AE336VK"))
        self.bot.procesar(msg(ADMIN, "/prueba guía a Tunuyán TR32 BA14 dni 90000003", 140))
        self.assertEqual(len(self.sis.creadas), 1)  # el "/" sigue siendo un comando, no un número de ejes
        self.bot.procesar(boton(ADMIN, "ejes:3"))
        self.assertIn("BA26", self.bot.flota["bateas"])

    def test_un_chofer_no_puede_contestar_los_ejes(self):
        self.bot.procesar(msg(ADMIN, "/batea BA26 AE336VK"))
        self.bot.procesar(boton(CHOFER, "ejes:2"))
        self.assertNotIn("BA26", self.bot.flota["bateas"])


class TestOrigenDestino(unittest.TestCase):
    """Botones de cambio de origen y destino, con las direcciones ya cargadas en la flota."""
    setUp, tearDown, pedir, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.pedir, TestFlujo.alta

    @staticmethod
    def datos(botones):
        return [d for fila in (botones or []) for _, d in fila]

    def test_la_confirmacion_ofrece_cambiar_origen_y_destino(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia a tunuyan TR20 BA20 para Chofer Ejemplo 1", 5))
        pregunta = self.tg.a(CHOFER)[-1]
        self.assertIn(f"org:{CHOFER}:5", self.datos(pregunta["botones"]))
        self.assertIn(f"dest:{CHOFER}:5", self.datos(pregunta["botones"]))

    def test_al_preguntar_el_destino_ofrece_las_direcciones(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR20 BA20", 5))
        pide = self.tg.a(CHOFER)[-1]
        self.assertIn("Tocá una dirección", pide["texto"])
        datos = self.datos(pide["botones"])
        self.assertIn(f"dest=san_martin:{CHOFER}:5", datos)
        self.assertNotIn(f"dest=lujan:{CHOFER}:5", datos)  # Luján es el origen del TR20: no se ofrece

    def test_elegir_el_destino_con_el_boton_lleva_a_confirmar(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR20 BA20", 5))
        self.bot.procesar(boton(CHOFER, f"dest=san_martin:{CHOFER}:5"))
        self.assertIn("→ Planta San Martín", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(boton(CHOFER, f"si:{CHOFER}:5"))
        self.assertEqual(len(self.sis.creadas), 1)

    def test_otro_origen_lista_las_direcciones_y_cambia_el_viaje(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia a tunuyan TR20 BA20 para Chofer Ejemplo 1", 5))
        self.bot.procesar(boton(CHOFER, f"org:{CHOFER}:5"))
        lista = self.tg.a(CHOFER)[-1]
        self.assertIn("¿Desde dónde sale?", lista["texto"])
        datos = self.datos(lista["botones"])
        self.assertIn(f"org=godoy_cruz:{CHOFER}:5", datos)
        self.assertNotIn(f"org=tunuyan:{CHOFER}:5", datos)  # Tunuyán es el destino: no puede ser también el origen
        self.bot.procesar(boton(CHOFER, f"org=godoy_cruz:{CHOFER}:5"))
        self.assertIn("Planta Principal (Godoy Cruz) → Planta Tunuyán", self.tg.a(CHOFER)[-1]["texto"])

    def test_el_boton_es_solo_del_que_pidio(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia a tunuyan TR20 BA20 para Chofer Ejemplo 1", 5))
        antes = len(self.tg.enviados)
        self.bot.procesar(boton(4444, f"dest=san_martin:{CHOFER}:5"))
        self.assertEqual(len(self.tg.enviados), antes)
        self.assertEqual(self.estado.d["pedidos"][f"{CHOFER}:5"]["destino"], "tunuyan")


class TestComandosNuevos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.estado = Estado(Path(self.tmp.name) / "estado.json")
        self.tg, self.gh = FakeTG(), FakeGitHub()
        self.bot = Bot(self.tg, FakeSistema(), FLOTA, self.estado, ADMIN, emitir=True, github=self.gh)

    def tearDown(self):
        self.tmp.cleanup()

    def alta(self, dni="90000001"):
        self.bot.procesar(msg(CHOFER, f"/alta {dni}"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))

    def test_menu_de_comandos_por_scope_y_solo_si_cambia(self):
        self.assertTrue(self.bot.cargar_menu())
        (s1, todos), (s2, admin) = self.tg.menus
        self.assertEqual(s1, {"type": "default"})
        self.assertEqual(s2, {"type": "chat", "chat_id": ADMIN})
        self.assertEqual([c for c, _ in todos], ["start", "alta", "id", "mejora", "direcciones"])
        self.assertEqual([c for c, _ in admin], ["start", "alta", "id", "mejora", "direcciones", "estado", "flota", "chofer",
                                                 "tractor", "batea", "conjunto", "baja", "deshacer", "parejas",
                                                 "pausa",
                                                 "seguir", "prueba", "pdf", "auditoria", "permiso", "permisos", "invitar", "qr"])
        self.assertTrue(all(0 < len(d) <= 256 and c.islower() for c, d in admin))
        # Otra corrida con el mismo menú no lo vuelve a mandar
        otro = Bot(self.tg, FakeSistema(), FLOTA, Estado(self.estado.ruta), ADMIN)
        self.assertFalse(otro.cargar_menu())
        self.assertEqual(len(self.tg.menus), 2)

    def test_menu_que_falla_no_corta_y_se_reintenta(self):
        self.tg.falla_menu = True
        self.assertFalse(self.bot.cargar_menu())
        self.assertNotIn("menu_hash", self.estado.d)
        self.tg.falla_menu = False
        self.assertTrue(self.bot.cargar_menu())

    def test_tractor_con_batea_y_chofer_en_un_mensaje(self):
        self.bot.procesar(msg(ADMIN, "/batea BA23 AB123CD"))
        self.bot.procesar(msg(ADMIN, "3 ejes"))  # los ejes también se pueden escribir
        self.bot.procesar(msg(ADMIN, "/tractor TR40 AB124CD 6 BA23 Ejemplo"))  # "Ejemplo" nombra a todos
        self.assertIn("coincide con más de un chofer", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/tractor TR40 AB124CD 6 BA23 90000006"))
        t = self.bot.flota["tractores"]["TR40"]
        # Sin parejas fijas: la batea solo sirve para saber los ejes del tractor (6 - 3 = 3)
        self.assertEqual((t["dominio"], t["ejes_tractor"], t.get("batea"), t["chofer"]), ("AB124CD", 3, None, "90000006"))
        respuesta = self.tg.a(ADMIN)[-1]["texto"]
        self.assertTrue(respuesta.startswith("✅ Tractor agregado: TR40 (AB124CD) · 3 ejes (+3 de la batea = 6) · "
                                             "Chofer Ejemplo 6"))
        self.assertNotIn("TR14", respuesta)  # una línea, no la flota entera
        # Corregir el mismo tractor dice "actualizado" y conserva el chofer
        self.bot.procesar(msg(ADMIN, "/tractor TR40 AB124CD 2"))
        self.assertIn("Tractor actualizado: TR40 (AB124CD) · 2 ejes (+3 de la batea = 5) · Chofer Ejemplo 6",
                      self.tg.a(ADMIN)[-1]["texto"])

    def test_tractor_con_chofer_por_nombre(self):
        flota = dict(FLOTA, choferes=FLOTA["choferes"] + [{"nombre": "PEDRO TORRES", "dni": "33000111"}])
        bot = Bot(self.tg, FakeSistema(), flota, self.estado, ADMIN)
        bot.procesar(msg(ADMIN, "/tractor TR41 AB125CD 6 BA20 con Torres"))
        t = bot.flota["tractores"]["TR41"]
        self.assertEqual((t.get("batea"), t["chofer"]), (None, "33000111"))
        self.assertIn("Pedro Torres", self.tg.a(ADMIN)[-1]["texto"])

    def test_tractor_con_batea_o_chofer_desconocidos_no_se_guarda(self):
        self.bot.procesar(msg(ADMIN, "/tractor TR40 AB124CD 6 BA77"))
        self.assertIn("No conozco la batea BA77", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/tractor TR40 AB124CD 6 BA20 Gutierrez"))
        self.assertIn("No encuentro al chofer «GUTIERREZ»", self.tg.a(ADMIN)[-1]["texto"])
        self.assertNotIn("TR40", self.bot.flota["tractores"])
        self.assertEqual(self.estado.d["flota_cambios"], [])

    def test_chofer_confirma_en_una_linea(self):
        self.bot.procesar(msg(ADMIN, "/chofer 30.123.456 Juan Perez"))
        self.assertEqual(self.tg.a(ADMIN)[-1]["texto"],
                         "✅ Chofer agregado: JUAN PEREZ (DNI 30123456) y con el alta aprobada.\n"
                         "Mandale su link con el botón o mostrale el QR que te mando abajo: lo toca o lo "
                         "escanea, aprieta «Iniciar» y queda adentro.")
        chat, url, titulo = self.tg.fotos[-1]  # y el QR de su link personal
        self.assertEqual(chat, ADMIN)
        self.assertIn("t.me%2Fguias_bot%3Fstart%3D", url)
        self.assertIn("QR de Juan Perez", titulo)
        self.bot.procesar(msg(ADMIN, "/chofer 30123456 Juan Perez Gomez"))
        self.assertIn("Chofer corregido: JUAN PEREZ GOMEZ", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/chofer 90000001 Chofer Ejemplo Uno"))
        self.assertIn("Chofer corregido", self.tg.a(ADMIN)[-1]["texto"])

    def test_mejora_de_chofer_avisa_al_admin_y_crea_issue(self):
        self.alta("90000001")
        self.bot.procesar(msg(CHOFER, "/mejora que el bot me mande la guía también por mail a la oficina", 40))
        self.assertEqual(self.tg.a(CHOFER)[-1]["texto"], "Recibido, se lo pasé a Marcelo.")
        titulo, cuerpo, etiquetas = self.gh.issues[0]
        self.assertEqual(titulo, "que el bot me mande la guía también…")
        self.assertIn("que el bot me mande la guía también por mail a la oficina", cuerpo)
        self.assertIn("chofer Chofer Ejemplo 1", cuerpo)
        self.assertIn("Fecha:", cuerpo)
        self.assertEqual(etiquetas, ["mejora"])
        aviso = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Pedido de mejora de chofer Chofer Ejemplo 1", aviso)
        self.assertIn("https://github.com/x/y/issues/1", aviso)

    def test_mejora_de_cantera_y_del_admin(self):
        self.bot.procesar(msg(3000, "/alta 30-71234567-1 FRETTES S.A."))
        self.bot.procesar(boton(ADMIN, "cant_ok:3000"))
        self.bot.procesar(msg(3000, "/mejora mandar los pedidos con el número de remito"))
        self.assertEqual(self.tg.a(3000)[-1]["texto"], "Recibido, se lo pasé a Marcelo.")
        self.assertIn("cantera FRETTES S.A.", self.gh.issues[0][1])
        self.bot.procesar(msg(ADMIN, "/mejora avisar a la mañana cuántas guías salieron ayer"))
        self.assertIn("Mejora registrada. Anotado en GitHub: https://github.com/x/y/issues/2",
                      self.tg.a(ADMIN)[-1]["texto"])

    def test_mejora_si_falla_github_igual_avisa(self):
        self.bot.github = FakeGitHub(falla=True)
        self.alta("90000001")
        self.bot.procesar(msg(CHOFER, "/mejora algo"))
        self.assertEqual(self.tg.a(CHOFER)[-1]["texto"], "Recibido, se lo pasé a Marcelo.")
        aviso = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("«algo»", aviso)
        self.assertIn("No pude anotarlo en GitHub", aviso)

    def test_mejora_sin_alta_o_sin_texto(self):
        self.bot.procesar(msg(CHOFER, "/mejora quiero algo"))
        self.assertIn("primero tenés que estar dado de alta", self.tg.a(CHOFER)[-1]["texto"])
        self.alta("90000001")
        self.bot.procesar(msg(CHOFER, "/mejora"))
        self.assertIn("Contame qué querés cambiar", self.tg.a(CHOFER)[-1]["texto"])
        self.assertEqual(self.gh.issues, [])

    def test_start_y_ayuda_mencionan_mejora(self):
        self.bot.procesar(msg(CHOFER, "/start"))
        self.assertIn("/mejora", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "hola"))
        texto = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("/mejora", texto)
        self.assertIn("/tractor TR40 AB123CD 3 Torres", texto)


class TestAvisarAlChofer(unittest.TestCase):
    """El que pidió la guía no puede quedar esperando sin saber."""
    setUp, tearDown, pedir, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.pedir, TestFlujo.alta

    def test_pedido_cortado_se_le_avisa_al_chofer_y_al_admin(self):
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        p = list(self.estado.d["pedidos"].values())[-1]
        p["estado"] = "emitiendo"
        self.bot.revisar_colgados()
        self.assertEqual(p["estado"], "revisar")
        self.assertIn("se cortó", self.tg.a(ADMIN)[-1]["texto"])
        self.assertIn("quedó a medias", self.tg.a(CHOFER)[-1]["texto"])

    def test_pedido_vencido_de_ayer_se_le_avisa_al_chofer(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia TR21 BA15"))  # sin destino: queda esperando
        p = list(self.estado.d["pedidos"].values())[-1]
        p["creado"] = (datetime.now(G.ART) - timedelta(days=1)).isoformat()
        self.bot.revisar_colgados()
        self.assertEqual(p["estado"], "vencido")
        self.assertIn("pedila de nuevo", self.tg.a(CHOFER)[-1]["texto"])

    def test_si_el_sistema_no_responde_el_chofer_se_entera(self):
        self.alta()
        self.sis.falla_login = True
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        t = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("Ya le avisé a Marcelo", t)
        self.assertNotIn("lo está viendo", t)  # no prometer lo que nadie está haciendo
        self.assertTrue(any("Error con el sistema" in m["texto"] for m in self.tg.a(ADMIN)))

    def test_al_admin_no_se_le_avisa_dos_veces(self):
        self.bot.procesar(msg(ADMIN, "/alta 90000001"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{ADMIN}"))
        self.pedir(ADMIN, "guia a tunuyan TR21 BA15")
        p = list(self.estado.d["pedidos"].values())[-1]
        p["estado"] = "emitiendo"
        antes = len(self.tg.a(ADMIN))
        self.bot.revisar_colgados()
        self.assertEqual(len(self.tg.a(ADMIN)), antes + 1)


class TestFlotaPartida(unittest.TestCase):
    """/flota entera no entra cómoda en un mensaje: va por partes."""
    setUp, tearDown = TestFlujo.setUp, TestFlujo.tearDown

    def flota(self, arg=""):
        self.bot.procesar(msg(ADMIN, f"/flota {arg}".strip()))
        return self.tg.a(ADMIN)[-1]["texto"]

    def test_sin_argumento_da_los_numeros_y_las_opciones(self):
        t = self.flota()
        self.assertIn("Tractores:", t)
        self.assertIn("/flota tractores", t)
        self.assertNotIn("•", t)

    def test_cada_parte_trae_lo_suyo(self):
        tractores, bateas, choferes = self.flota("tractores"), self.flota("bateas"), self.flota("choferes")
        self.assertIn("TR21", tractores)
        self.assertNotIn("DNI", tractores)
        self.assertIn("ejes", bateas)
        self.assertIn("BA15", bateas)
        self.assertIn("90000002 CHOFER EJEMPLO 2", choferes)
        self.assertNotIn("BA15", choferes)

    def test_todo_junta_las_tres_partes(self):
        t = self.flota("todo")
        self.assertIn("TR21", t)
        self.assertIn("BA15", t)
        self.assertIn("90000002 CHOFER EJEMPLO 2", t)

    def test_choferes_marca_quien_no_esta_en_telegram(self):
        self.assertIn("sin Telegram", self.flota("choferes"))
        self.bot.procesar(msg(CHOFER, "/alta 90000001"))
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))
        lineas = [l for l in self.flota("choferes").split("\n") if "90000001" in l]
        self.assertEqual(len(lineas), 1)
        self.assertNotIn("sin Telegram", lineas[0])


class TestDeshacer(unittest.TestCase):
    setUp, tearDown = TestFlujo.setUp, TestFlujo.tearDown

    def test_deshace_el_ultimo_cambio_y_la_flota_vuelve_atras(self):
        self.bot.procesar(msg(ADMIN, "/batea BA77 AB123CD 2 ejes"))
        self.assertIn("BA77", self.bot.flota["bateas"])
        self.bot.procesar(msg(ADMIN, "/deshacer"))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Deshecho", t)
        self.assertIn("BA77", t)
        self.assertNotIn("BA77", self.bot.flota["bateas"])
        self.assertEqual(self.estado.d["flota_cambios"], [])

    def test_sin_cambios_lo_dice_y_no_rompe(self):
        self.bot.procesar(msg(ADMIN, "/deshacer"))
        self.assertIn("No hay ningún cambio", self.tg.a(ADMIN)[-1]["texto"])

    def test_deshacer_cancela_un_batea_esperando_los_ejes(self):
        self.bot.procesar(msg(ADMIN, "/batea BA77 AB123CD"))
        self.assertTrue(self.estado.d["flota_pend"])
        self.bot.procesar(msg(ADMIN, "/deshacer"))
        self.assertFalse(self.estado.d["flota_pend"])
        self.assertIn("cancelé", self.tg.a(ADMIN)[-1]["texto"])

    def test_solo_el_admin_deshace(self):
        self.bot.procesar(msg(CHOFER, "/deshacer"))
        self.assertIn("no disponible", self.tg.a(CHOFER)[-1]["texto"])


class TestResumenYDespertador(unittest.TestCase):
    setUp, tearDown, pedir, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.pedir, TestFlujo.alta

    def test_resumen_marca_estadistica_si_pasa_de_15(self):
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        for p in self.bot.estado.d["pedidos"].values():
            p["estado"] = "emitida"
        modelo = next(iter(self.bot.estado.d["pedidos"].values()))
        for i in range(15):
            self.bot.estado.d["pedidos"][f"x{i}"] = dict(modelo)
        self.assertTrue(self.bot.resumen_diario(desde_hora=0))
        self.assertIn("Estadística", self.tg.a(ADMIN)[-1]["texto"])

    def test_resumen_una_sola_vez_por_dia_y_con_lo_que_paso(self):
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.assertTrue(self.bot.resumen_diario(desde_hora=0))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Resumen del", t)
        self.assertIn("Guías emitidas: 1", t)
        antes = len(self.tg.a(ADMIN))
        self.assertFalse(self.bot.resumen_diario(desde_hora=0))
        self.assertEqual(len(self.tg.a(ADMIN)), antes)

    def test_sin_pedidos_no_manda_resumen(self):
        self.assertFalse(self.bot.resumen_diario(desde_hora=0))
        self.assertEqual(self.tg.a(ADMIN), [])

    def test_resumen_antes_de_la_hora_no_sale(self):
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.assertFalse(self.bot.resumen_diario(desde_hora=24))

    def pedido_de(self, cuando, estado="emitida", nombre="CHOFER TARDE", destino="tunuyan"):
        clave = f"x{len(self.estado.d['pedidos'])}"
        self.estado.d["pedidos"][clave] = {"clave": clave, "creado": cuando.isoformat(), "estado": estado,
                                           "nombre": nombre, "destino": destino, "texto": "guia a tunuyan",
                                           "chat": CHOFER, "msg": 1}
        return self.estado.d["pedidos"][clave]

    def test_el_resumen_cierra_el_dia_anterior_si_terminaron_tarde(self):
        """A veces terminan despues de las 19 y esas guias no entraban en ningun resumen (Marcelo)."""
        ayer = datetime.now(G.ART) - timedelta(days=1)
        self.pedido_de(ayer.replace(hour=21, minute=30))
        self.pedido_de(datetime.now(G.ART).replace(hour=9), nombre="CHOFER DE HOY")
        self.assertTrue(self.bot.resumen_diario(desde_hora=0))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Resumen del", t)
        self.assertIn("Chofer De Hoy", t)
        self.assertIn(f"Cierre del {ayer.strftime('%d/%m')}", t)
        self.assertIn("Chofer Tarde", t)

    def a_las_20(self, hacer):
        """Corre `hacer` como si fueran las 20 de hoy, para no depender de la hora del test."""
        momento = datetime.now(G.ART).replace(hour=20, minute=0, second=0, microsecond=0)

        class Reloj(datetime):
            @classmethod
            def now(cls, tz=None):
                return momento
        import bot.flujo as F
        real = F.datetime
        F.datetime = Reloj
        try:
            return hacer()
        finally:
            F.datetime = real

    def test_un_dia_de_ayer_ya_contado_no_se_repite(self):
        ayer = datetime.now(G.ART) - timedelta(days=1)
        self.pedido_de(ayer.replace(hour=10))          # temprano y cerrado: ya salio en el resumen de ayer
        self.pedido_de(datetime.now(G.ART).replace(hour=9), nombre="CHOFER DE HOY")
        self.assertTrue(self.a_las_20(self.bot.resumen_diario))
        self.assertNotIn("Cierre del", self.tg.a(ADMIN)[-1]["texto"])

    def test_algo_de_ayer_sin_cerrar_vuelve_a_aparecer(self):
        self.pedido_de((datetime.now(G.ART) - timedelta(days=1)).replace(hour=10),
                       estado="revisar", nombre="CHOFER COLGADO")
        self.assertTrue(self.a_las_20(self.bot.resumen_diario))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Cierre del", t)
        self.assertIn("Chofer Colgado", t)
        self.assertNotIn("Resumen del", t)   # hoy no paso nada: solo el cierre de ayer

    def test_resumen_interactivo_sin_actividad(self):
        """/resumen sin pedidos devuelve mensaje de que no hubo actividad."""
        self.bot.procesar(msg(ADMIN, "/resumen"))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("no hubo actividad", t)

    def test_resumen_interactivo_con_emitidas_muestra_botones(self):
        """/resumen con guías emitidas muestra el resumen con botones PDFs y Links."""
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        self.bot.procesar(msg(ADMIN, "/resumen"))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Resumen", t)
        self.assertIn("Guías emitidas: 1", t)
        botones = self.tg.a(ADMIN)[-1]["botones"]
        self.assertIsNotNone(botones)
        botones_str = str(botones)
        self.assertIn("pdfs_dia", botones_str)
        self.assertIn("links_dia", botones_str)

    def test_resumen_boton_links_manda_links(self):
        """El botón 🔗 Links manda los links de las guías del día."""
        from bot.flujo import hoy_art
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15", mid=50)
        clave_pedido = f"{CHOFER}:50"
        self.estado.d["pedidos"][clave_pedido]["guia_id"] = "abc123"
        self.estado.guardar()
        self.bot.procesar(boton(ADMIN, f"links_dia:{hoy_art()}"))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("Links de guías del", t)
        self.assertIn("abc123", t)

    def test_resumen_boton_pdfs_manda_documentos(self):
        """El botón 📥 PDFs manda los archivos PDF de las guías del día."""
        from bot.flujo import hoy_art
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15", mid=51)
        clave_pedido = f"{CHOFER}:51"
        self.estado.d["pedidos"][clave_pedido]["guia_id"] = "def456"
        self.estado.guardar()
        self.bot.procesar(boton(ADMIN, f"pdfs_dia:{hoy_art()}"))
        docs = getattr(self.tg, "documentos", [])
        self.assertTrue(any("def456" in url for _, url in docs))

    def test_resumen_fecha_invalida(self):
        """/resumen con texto raro devuelve mensaje de error."""
        self.bot.procesar(msg(ADMIN, "/resumen noesunafecha"))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("No entendí", t)

    def test_parsear_fecha_resumen_vacio(self):
        """Sin argumento devuelve hoy."""
        from bot.flujo import Bot, hoy_art
        self.assertEqual(Bot._parsear_fecha_resumen(""), hoy_art())

    def test_parsear_fecha_resumen_ayer(self):
        """'ayer' devuelve la fecha de ayer."""
        from bot.flujo import Bot, hoy_art
        ayer = (datetime.now(G.ART) - timedelta(days=1)).strftime("%Y-%m-%d")
        self.assertEqual(Bot._parsear_fecha_resumen("ayer"), ayer)

    def test_parsear_fecha_resumen_dia_mes(self):
        """'25/11' devuelve la fecha del año actual."""
        from bot.flujo import Bot
        resultado = Bot._parsear_fecha_resumen("25/11")
        self.assertTrue(resultado.endswith("-11-25"))


class TestParejas(unittest.TestCase):
    """Qué conjuntos conviene registrar en Mis Camiones: cada batea entra en un solo camión."""
    setUp, tearDown = TestFlujo.setUp, TestFlujo.tearDown

    def test_cuenta_los_viajes_y_propone_un_conjunto_por_tractor_y_por_batea(self):
        hoy = datetime.now(timezone.utc).isoformat()[:19] + ".000Z"
        tr21, tr20 = FLOTA["tractores"]["TR21"]["dominio"], FLOTA["tractores"]["TR20"]["dominio"]
        ba15, ba14 = FLOTA["bateas"]["BA15"], FLOTA["bateas"]["BA14"]
        self.sis.guias = lambda n=200: (
            [guia_previa(tr21, ba15, "RN7 KM 1072", "X", "SAN MARTIN", createdAt=hoy)] * 5 +
            [guia_previa(tr21, ba14, "RN7 KM 1072", "X", "SAN MARTIN", createdAt=hoy)] * 2 +
            [guia_previa(tr20, ba14, "RN7 KM 1072", "X", "SAN MARTIN", createdAt=hoy)] * 3)
        self.sis.camiones = lambda: [{"_id": "c", "patentePrincipal": tr21, "patenteAcoplado": ba15}]
        self.bot.procesar(msg(ADMIN, "/parejas"))
        t = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("1. TR21 + BA15 · 5 viajes · ya registrado", t)
        self.assertIn("2. TR20 + BA14 · 3 viajes", t)
        self.assertNotIn("3.", t)                      # TR21+BA14 no entra: los dos ya están tomados
        self.assertIn("Cubren 8 de 10 viajes (80%)", t)
        self.assertIn("TR21+BA14 (2)", t)
        self.assertIn("Falta registrar: TR20+BA14", t)

    def test_sin_guias_de_la_flota_lo_dice(self):
        self.sis.guias = lambda n=200: []
        self.bot.procesar(msg(ADMIN, "/parejas 6 meses"))
        self.assertIn("últimos 6 meses no encontré", self.tg.a(ADMIN)[-1]["texto"])

    def test_si_el_sistema_falla_lo_dice_y_no_rompe(self):
        self.sis.falla_login = True
        self.bot.procesar(msg(ADMIN, "/parejas"))
        self.assertIn("No pude leer las guías", self.tg.a(ADMIN)[-1]["texto"])

    def test_solo_el_admin(self):
        self.bot.procesar(msg(CHOFER, "/parejas"))
        self.assertIn("no disponible", self.tg.a(CHOFER)[-1]["texto"])


class TestDireccionesYMapas(unittest.TestCase):
    """Las direcciones precargadas, con link a Google Maps (Marcelo, 06/11)."""
    setUp, tearDown, pedir, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.pedir, TestFlujo.alta

    def test_direcciones_lista_todo_con_link_al_mapa(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "/direcciones"))
        t = self.tg.a(CHOFER)[-1]["texto"]
        for nombre in ("Ripiera Luján", "Planta Principal (Godoy Cruz)", "Planta San Martín",
                       "Planta Tunuyán", "Planta Luján"):
            self.assertIn(nombre, t)
        self.assertIn("HORMISERV SRL", t)
        self.assertIn("RN7 Km 1072, Luján de Cuyo, Mendoza", t)
        self.assertIn("https://www.google.com/maps/search/?api=1&query=RN7%20Km%201072", t)
        self.assertIn("comparte dirección", t)   # Planta Luján y la ripiera

    def test_la_pide_cualquiera_sin_estar_de_alta(self):
        self.bot.procesar(msg(4444, "/direcciones"))
        self.assertIn("Direcciones cargadas", self.tg.a(4444)[-1]["texto"])

    def test_al_confirmar_va_el_mapa_del_destino(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia a tunuyan TR20 BA20 para Chofer Ejemplo 1", 5))
        t = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("📍 Ripiera Luján → Planta Tunuyán", t)
        self.assertIn("query=RN40%20Km%2078", t)

    def test_la_guia_emitida_lleva_los_dos_mapas(self):
        self.alta()
        self.pedir(CHOFER, "guia a tunuyan TR21 BA15")
        t = self.tg.a(CHOFER)[-1]["texto"]
        self.assertIn("📍 Origen: https://www.google.com/maps/", t)
        self.assertIn("📍 Destino: https://www.google.com/maps/", t)

    def test_un_viaje_entre_dos_lugares_de_la_misma_direccion_no_se_emite(self):
        self.alta()
        self.bot.procesar(msg(CHOFER, "guia a tunuyan TR21 BA15", 7))
        p = self.estado.d["pedidos"][f"{CHOFER}:7"]
        p["destino"] = "planta_lujan"          # misma dirección que la ripiera, que es el origen
        self.bot.procesar(boton(CHOFER, f"si:{CHOFER}:7"))
        self.assertEqual(self.sis.creadas, [])
        self.assertIn("la misma dirección", self.tg.a(ADMIN)[-1]["texto"])

    def test_el_lugar_con_maps_propio_usa_ese_link(self):
        self.bot.flota["lugares"]["tunuyan"]["maps"] = "https://maps.app.goo.gl/ejemplo"
        self.bot.procesar(msg(ADMIN, "/direcciones"))
        self.assertIn("https://maps.app.goo.gl/ejemplo", self.tg.a(ADMIN)[-1]["texto"])


class TestGitHub(unittest.TestCase):
    def test_reintenta_sin_etiqueta_si_github_la_rechaza(self):
        from bot.github import GitHub
        gh, llamadas = GitHub("t", "x/y"), []

        def post(titulo, cuerpo, etiquetas):
            llamadas.append(etiquetas)
            if etiquetas:
                raise RuntimeError("GitHub issues: HTTP 422 b'label'")
            return "https://github.com/x/y/issues/9"
        gh._post_issue = post
        self.assertEqual(gh.crear_issue("t", "c", ["mejora"]), "https://github.com/x/y/issues/9")
        self.assertEqual(llamadas, [["mejora"], []])


class TestPDF(unittest.TestCase):
    GID = "6aec62107f667a4237089b9f"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.estado = Estado(Path(self.tmp.name) / "estado.json")
        self.tg, self.sis = FakeTG(), FakeSistema()
        self.bot = Bot(self.tg, self.sis, FLOTA, self.estado, ADMIN, emitir=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_pdf_reenvia_una_guia_por_id_o_link(self):
        url = f"https://transporteminero.mendoza.gov.ar/guiadownload/{self.GID}"
        self.bot.procesar(msg(ADMIN, f"/pdf {self.GID}"))
        self.bot.procesar(msg(ADMIN, f"/pdf {url}"))
        self.assertEqual(self.tg.documentos, [(ADMIN, url), (ADMIN, url)])
        self.bot.procesar(msg(ADMIN, "/pdf cualquiera"))
        self.assertIn("Decime el ID", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(CHOFER, f"/pdf {self.GID}"))  # solo el admin
        self.assertEqual(len(self.tg.documentos), 2)

    def test_pdf_acepta_los_ultimos_caracteres_como_los_muestra_la_auditoria(self):
        otra = "6b1b8ad1465f97582c1b8ad1"
        ped = self.estado.d["pedidos"]
        ped["a"] = {"estado": "emitida", "guia_id": self.GID, "creado": "2026-12-01T10:00:00-03:00", "nombre": "UNO"}
        ped["b"] = {"estado": "emitida", "guia_id": otra, "creado": "2026-12-02T10:00:00-03:00", "nombre": "DOS"}
        url = "https://transporteminero.mendoza.gov.ar/guiadownload/{}"
        self.bot.procesar(msg(ADMIN, f"/pdf …{otra[-6:]}"))          # con los puntitos de la auditoría
        self.bot.procesar(msg(ADMIN, f"/pdf {self.GID[-6:]}"))        # sin ellos
        self.assertEqual(self.tg.documentos, [(ADMIN, url.format(otra)), (ADMIN, url.format(self.GID))])
        self.bot.procesar(msg(ADMIN, "/pdf ffffff"))                 # no hay ninguna así
        self.assertIn("No encontré", self.tg.a(ADMIN)[-1]["texto"])
        ped["c"] = {"estado": "emitida", "guia_id": "0" * 18 + otra[-6:], "creado": "2026-12-03T10:00:00-03:00",
                    "nombre": "TRES"}
        self.bot.procesar(msg(ADMIN, f"/pdf {otra[-6:]}"))           # dos terminan igual: no adivina
        self.assertIn("más de una", self.tg.a(ADMIN)[-1]["texto"])
        self.assertEqual(len(self.tg.documentos), 2)

    def test_si_el_pdf_no_sale_avisa_al_admin_con_el_motivo(self):
        self.tg.falla_pdf = True
        self.bot.procesar(msg(ADMIN, "/prueba guía a Tunuyán TR32 BA14 dni 90000003", 110))
        self.assertEqual(len(self.sis.creadas), 1)  # la guía sale igual
        aviso = self.tg.a(ADMIN)[-1]["texto"]
        self.assertIn("No pude mandar el PDF de la guía nuevo123", aviso)
        self.assertIn("HTTP 404 al bajarlo", aviso)
        self.assertIn("guiadownload/nuevo123", aviso)


class TestPDFPendientes(unittest.TestCase):
    setUp, tearDown = TestPDF.setUp, TestPDF.tearDown

    def test_pdf_solo_reenvia_los_de_hoy_que_le_faltan_a_marcelo(self):
        from bot.flujo import hoy_art
        hoy = hoy_art() + "T10:00:00-03:00"
        ped = self.estado.d["pedidos"]
        ped["a"] = {"estado": "emitida", "guia_id": "a" * 24, "creado": hoy, "nombre": "UNO"}
        ped["b"] = {"estado": "emitida", "guia_id": "b" * 24, "creado": hoy, "nombre": "DOS", "pdf_admin": True}
        ped["c"] = {"estado": "emitida", "guia_id": "c" * 24, "creado": "2026-01-01T10:00:00-03:00", "nombre": "TRES"}
        ped["d"] = {"estado": "cancelado", "creado": hoy, "nombre": "CUATRO"}
        self.bot.procesar(msg(ADMIN, "/pdf"))
        url = "https://transporteminero.mendoza.gov.ar/guiadownload/" + "a" * 24
        self.assertEqual(self.tg.documentos, [(ADMIN, url)])
        self.assertIn("Te mando 1 PDF", self.tg.a(ADMIN)[-1]["texto"])
        self.assertTrue(ped["a"]["pdf_admin"])
        self.bot.procesar(msg(ADMIN, "/pdf"))  # ya no falta ninguno
        self.assertEqual(len(self.tg.documentos), 1)
        self.assertIn("No te falta ningún PDF", self.tg.a(ADMIN)[-1]["texto"])

    def test_pdf_solo_incluye_tambien_las_viejas_cuyo_pdf_fallo(self):
        from bot.flujo import hoy_art
        hoy = hoy_art() + "T10:00:00-03:00"
        ped = self.estado.d["pedidos"]
        ped["a"] = {"estado": "emitida", "guia_id": "a" * 24, "creado": hoy, "nombre": "UNO"}
        ped["v"] = {"estado": "emitida", "guia_id": "e" * 24, "creado": "2026-12-02T08:11:00-03:00", "nombre": "VIEJA",
                    "pdf_admin": False}                      # falló de verdad (se anotó)
        ped["s"] = {"estado": "emitida", "guia_id": "f" * 24, "creado": "2026-11-01T10:00:00-03:00",
                    "nombre": "SIN DATO"}                    # de antes de anotar entregas: no se manda
        ped["o"] = {"estado": "emitida", "guia_id": "9" * 24, "creado": "2026-12-03T10:00:00-03:00", "nombre": "OK",
                    "pdf_admin": True}
        self.bot.procesar(msg(ADMIN, "/pdf"))
        url = "https://transporteminero.mendoza.gov.ar/guiadownload/"
        self.assertEqual(self.tg.documentos, [(ADMIN, url + "e" * 24), (ADMIN, url + "a" * 24)])
        self.assertTrue(ped["v"]["pdf_admin"])
        self.assertIsNone(ped["s"].get("pdf_admin"))

    def test_si_falla_el_envio_queda_pendiente(self):
        from bot.flujo import hoy_art
        self.estado.d["pedidos"]["a"] = {"estado": "emitida", "guia_id": "a" * 24,
                                         "creado": hoy_art() + "T10:00:00-03:00", "nombre": "UNO"}
        self.tg.falla_pdf = True
        self.bot.procesar(msg(ADMIN, "/pdf"))
        self.assertFalse(self.estado.d["pedidos"]["a"].get("pdf_admin"))

    def test_conjunto_asigna_el_chofer(self):
        self.bot.procesar(msg(ADMIN, "/conjunto TR18 90000006 Godoy Cruz"))
        self.assertEqual(self.bot.flota["tractores"]["TR18"]["chofer"], "90000006")
        self.assertIn("2 ejes (+3 de la batea = 5)", self.tg.a(ADMIN)[-1]["texto"])


class TestEjesSumados(unittest.TestCase):
    """Datos de Marcelo 05/11: TR14/18/20/35 tienen 2 ejes, TR21/23/32/34 tienen 3; las bateas, 3.
    Sin parejas fijas: el total se suma con la batea que dice cada pedido."""
    setUp, tearDown = TestPDF.setUp, TestPDF.tearDown

    def tractor(self, tr):
        return self.bot.flota["tractores"][tr]["ejes_tractor"]

    def test_ejes_de_cada_tractor(self):
        self.assertEqual([self.tractor(k) for k in ("TR14", "TR18", "TR20", "TR35", "TR21", "TR23", "TR32", "TR34", "VL11")],
                         [2, 2, 2, 2, 3, 3, 3, 3, 2])
        self.assertFalse(any("batea" in t for t in self.bot.flota["tractores"].values()))  # nada fijo

    def test_la_guia_suma_la_batea_del_pedido(self):
        self.bot.procesar(msg(ADMIN, "/batea BA30 AB123CD 2 ejes"))
        self.assertIn("cargada, 2 ejes", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/prueba guía a Tunuyán TR32 BA30 dni 90000003", 120))
        self.assertEqual(self.sis.creadas[-1]["cantidadEjes"], 5)  # 3 del tractor + 2 de la batea
        self.bot.procesar(msg(ADMIN, "/prueba guía a Tunuyán TR32 BA14 dni 90000003", 121))
        self.assertEqual(self.sis.creadas[-1]["cantidadEjes"], 6)

    def test_tractor_nuevo_con_ejes_del_tractor_o_total(self):
        self.bot.procesar(msg(ADMIN, "/batea BA31 AC111AA"))
        self.bot.procesar(boton(ADMIN, "ejes:3"))
        self.bot.procesar(msg(ADMIN, "/tractor TR41 AD222BB 2"))
        self.assertEqual(self.tractor("TR41"), 2)
        self.bot.procesar(msg(ADMIN, "/tractor TR42 AD333CC 6 BA31"))
        self.assertEqual(self.tractor("TR42"), 3)

    def test_sugiere_la_ultima_batea_usada(self):
        self.bot.procesar(msg(ADMIN, "/prueba guía a Tunuyán TR32 BA20 dni 90000003", 130))
        self.bot.procesar(msg(ADMIN, "/prueba guía a Tunuyán TR32 dni 90000003", 131))
        self.assertIn("la última vez el TR32 fue con la BA20", self.tg.a(ADMIN)[-1]["texto"])


class RespuestaFalsa:
    def __init__(self, cuerpo, tipo="application/pdf"):
        self.cuerpo, self.headers = cuerpo, {"Content-Type": tipo}

    def read(self):
        return self.cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestTelegramDocumento(unittest.TestCase):
    URL = "https://transporteminero.mendoza.gov.ar/guiadownload/abc"

    def setUp(self):
        from unittest import mock
        from bot import telegram as T
        self.pedidos, self.respuestas = [], []
        self.tg = T.Telegram("TOKEN")
        self.parches = [mock.patch.object(T.urllib.request, "urlopen", side_effect=self.urlopen),
                        mock.patch.object(T.time, "sleep")]
        for p in self.parches:
            p.start()

    def tearDown(self):
        for p in self.parches:
            p.stop()

    def urlopen(self, req, timeout=None):
        self.pedidos.append(req)
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def test_sube_el_pdf_como_multipart_bien_armado(self):
        self.respuestas = [RespuestaFalsa(b"%PDF-1.4 hola"),
                           RespuestaFalsa(json.dumps({"ok": True, "result": {"message_id": 7}}).encode())]
        self.assertEqual(self.tg.enviar_documento(55, self.URL, "Guía abc – X", 12), {"message_id": 7})
        bajada, subida = self.pedidos
        self.assertEqual(bajada.full_url, self.URL)
        self.assertIn("Mozilla", bajada.get_header("User-agent"))
        self.assertTrue(subida.full_url.endswith("/sendDocument"))
        limite = subida.get_header("Content-type").split("boundary=")[1]
        cuerpo = subida.data
        self.assertTrue(cuerpo.startswith(f"--{limite}\r\n".encode()))
        self.assertTrue(cuerpo.endswith(f"--{limite}--\r\n".encode()))
        for campo, valor in (("chat_id", "55"), ("reply_to_message_id", "12"),
                             ("allow_sending_without_reply", "true"), ("caption", "Guía abc – X")):
            self.assertIn(f'name="{campo}"\r\n\r\n{valor}\r\n'.encode(), cuerpo)
        self.assertIn(b'name="document"; filename="guia-abc.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
                      b"%PDF-1.4 hola\r\n", cuerpo)

    def test_reintenta_si_el_pdf_todavia_no_esta(self):
        self.respuestas = [RespuestaFalsa(b"<html>generando</html>", "text/html"), RespuestaFalsa(b"%PDF-1.4"),
                           RespuestaFalsa(json.dumps({"result": {"message_id": 8}}).encode())]
        self.assertEqual(self.tg.enviar_documento(55, self.URL), {"message_id": 8})

    def test_si_fallan_los_dos_intentos_dice_por_que(self):
        import io
        import urllib.error as E

        def no_esta():
            return E.HTTPError(self.URL, 404, "nf", {}, io.BytesIO(b""))
        self.respuestas = [no_esta(), no_esta(), no_esta(),
                           E.HTTPError("x", 400, "bad", {}, io.BytesIO(b'{"description":"wrong file"}'))]
        with self.assertRaises(RuntimeError) as cm:
            self.tg.enviar_documento(55, self.URL)
        self.assertIn("HTTP 404 al bajarlo", str(cm.exception))
        self.assertIn("HTTP 400", str(cm.exception))
        self.assertNotIn("TOKEN", str(cm.exception))


class TestChoferDaElAlta(unittest.TestCase):
    """/chofer (o /choferes) agrega al chofer Y le da el alta (pedido de Marcelo, 11/11)."""
    setUp, tearDown = TestFlujo.setUp, TestFlujo.tearDown

    def test_si_ya_habia_pedido_alta_queda_adentro_y_se_le_avisa(self):
        self.bot.procesar(msg(CHOFER, "/alta 15234658"))  # DNI que no estaba en la lista
        self.bot.procesar(msg(ADMIN, "/choferes 15234658 Pepe Honguito"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "15234658")
        self.assertIn("ya podés pedirnos guías", self.tg.a(CHOFER)[-1]["texto"])
        self.assertIn("Chofer agregado: PEPE HONGUITO (DNI 15234658) y dado de alta", self.tg.a(ADMIN)[-1]["texto"])

    def test_si_todavia_no_pidio_su_primer_alta_entra_sin_aprobar(self):
        self.bot.procesar(msg(ADMIN, "/choferes 15234658 Pepe Honguito"))
        self.assertIn("con el alta aprobada", self.tg.a(ADMIN)[-1]["texto"])
        self.assertNotIn("/alta", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(CHOFER, "/alta 15234658"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "15234658")
        self.assertIn("ya podés pedirnos guías", self.tg.a(CHOFER)[-1]["texto"])
        self.assertFalse(any("alta_ok" in str(m["botones"]) for m in self.tg.a(ADMIN)))  # nada para aprobar
        # Una sola vez: otra cuenta con el mismo DNI vuelve a pedir aprobación
        self.bot.procesar(msg(3000, "/alta 15234658"))
        self.assertNotIn("3000", self.estado.d["choferes"])
        self.assertTrue(self.tg.a(ADMIN)[-1]["botones"])

    def test_si_esperaba_aprobacion_el_chofer_lo_aprueba(self):
        self.bot.procesar(msg(CHOFER, "/alta 90000001"))  # está en la lista: queda esperando
        self.bot.procesar(msg(ADMIN, "/chofer 90000001 Chofer Ejemplo Uno"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "90000001")
        self.assertEqual(self.estado.d["altas"], {})

    def test_choferes_solo_da_la_lista(self):
        self.bot.procesar(msg(ADMIN, "/choferes"))
        self.assertIn("• 90000001 CHOFER EJEMPLO 1", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/tractores"))
        self.assertIn("TR20", self.tg.a(ADMIN)[-1]["texto"])


class TestPermisos(unittest.TestCase):
    """Ayudantes de Marcelo: /permiso <quién> <todo | nada | permisos sueltos>."""
    setUp, tearDown, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.alta
    AYUDANTE = 712345678

    def test_sin_permiso_no_puede(self):
        self.bot.procesar(msg(self.AYUDANTE, "/chofer 15234658 Pepe Honguito"))
        self.assertEqual(self.tg.a(self.AYUDANTE)[-1]["texto"], "Comando no disponible.")
        self.bot.procesar(msg(self.AYUDANTE, "/permiso 712345678 todo"))  # solo Marcelo da permisos
        self.assertEqual(self.estado.d["permisos"], {})

    def test_permiso_por_id_y_solo_esos_comandos(self):
        self.bot.procesar(msg(ADMIN, f"/permiso {self.AYUDANTE} choferes alta"))
        self.assertEqual(self.estado.d["permisos"][str(self.AYUDANTE)]["permisos"], ["alta", "chofer"])
        self.assertIn("Marcelo te dio permiso para: alta, chofer", self.tg.a(self.AYUDANTE)[-1]["texto"])
        self.bot.procesar(msg(self.AYUDANTE, "/chofer 15234658 Pepe Honguito"))
        self.assertIn("Chofer agregado: PEPE HONGUITO", self.tg.a(self.AYUDANTE)[-1]["texto"])
        self.assertIn("ID 712345678 cargó: ✅ Chofer agregado", self.tg.a(ADMIN)[-1]["texto"])  # Marcelo se entera
        self.assertEqual(self.bot.flota["choferes"][-1]["dni"], "15234658")
        self.bot.procesar(msg(self.AYUDANTE, "/batea BA23 AB123CD 3 ejes"))
        self.assertIn("no lo tenés habilitado", self.tg.a(self.AYUDANTE)[-1]["texto"])
        self.assertNotIn("BA23", self.bot.flota["bateas"])
        self.bot.procesar(msg(self.AYUDANTE, "/permiso 712345678 todo"))
        self.assertNotEqual(self.estado.d["permisos"][str(self.AYUDANTE)]["permisos"], ["todo"])

    def test_ayudante_aprueba_altas(self):
        self.bot.procesar(msg(ADMIN, f"/permiso {self.AYUDANTE} alta"))
        self.bot.procesar(msg(CHOFER, "/alta 90000001"))
        self.assertTrue(self.tg.a(self.AYUDANTE)[-1]["botones"])  # el pedido de alta le llega a él también
        self.assertTrue(self.tg.a(ADMIN)[-1]["botones"])
        self.bot.procesar(boton(self.AYUDANTE, f"alta_ok:{CHOFER}"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "90000001")
        self.assertIn("lo hizo ID 712345678", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(boton(ADMIN, f"alta_ok:{CHOFER}"))  # Marcelo llega tarde: no se rompe nada
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "90000001")

    def test_permiso_todo_por_nombre_de_chofer_y_sacarlo(self):
        self.alta("90000001")  # el ayudante es un chofer con Telegram: se lo nombra por el apellido o DNI
        self.bot.procesar(msg(ADMIN, "/permiso 90000001 todo"))
        self.assertEqual(self.estado.d["permisos"][str(CHOFER)]["permisos"], ["todo"])
        self.bot.procesar(msg(CHOFER, "/batea BA23 AB123CD"))
        self.bot.procesar(boton(CHOFER, "ejes:3"))
        self.assertEqual(self.bot.flota["bateas"]["BA23"], "AB123CD")
        self.bot.procesar(msg(CHOFER, "/permiso 90000001 nada"))  # "todo" no incluye dar permisos
        self.assertIn(str(CHOFER), self.estado.d["permisos"])
        self.bot.procesar(msg(ADMIN, "/permisos"))
        self.assertIn("(ID 2000): todo", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/permiso 90000001 nada"))
        self.assertEqual(self.estado.d["permisos"], {})
        self.bot.procesar(msg(CHOFER, "/batea BA24 AB124CD 3 ejes"))
        self.assertNotIn("BA24", self.bot.flota["bateas"])

    def test_menu_del_ayudante_solo_con_lo_suyo(self):
        self.bot.procesar(msg(ADMIN, f"/permiso {self.AYUDANTE} tractor pausa"))
        suyo = [lista for scope, lista in self.tg.menus if scope.get("chat_id") == self.AYUDANTE][-1]
        self.assertEqual([c for c, _ in suyo], ["start", "alta", "id", "mejora", "direcciones",
                                                "tractor", "pausa", "seguir"])

    def test_quien_desconocido(self):
        self.bot.procesar(msg(ADMIN, "/permiso Fulano todo"))
        self.assertIn("No encuentro a «Fulano»", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/permiso Fulano"))
        self.assertIn("Así: /permiso", self.tg.a(ADMIN)[-1]["texto"])


class TestPermisosConS(unittest.TestCase):
    setUp, tearDown, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.alta

    def test_permisos_con_datos_da_el_permiso(self):
        self.alta("90000001")
        self.bot.procesar(msg(ADMIN, "/permisos 90000001 alta"))
        self.assertEqual(self.estado.d["permisos"][str(CHOFER)]["permisos"], ["alta"])


class TestConjuntosProbables(unittest.TestCase):
    """Tractor, batea y chofer no son fijos: lo que el bot propone sale de las últimas guías emitidas."""
    setUp, tearDown, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.alta

    def viaje(self, dni, tractor, batea, hace_horas):
        creado = (datetime.now(G.ART) - timedelta(hours=hace_horas)).isoformat()
        clave = f"h:{dni}:{tractor}:{hace_horas}"
        self.estado.d["pedidos"][clave] = {"clave": clave, "estado": "emitida", "dni": dni, "tractor": tractor,
                                           "batea": batea, "creado": creado, "uid": 1, "chat": 1}

    def test_sin_tractor_propone_el_conjunto_de_su_ultimo_viaje(self):
        self.viaje("90000003", "TR21", "BA14", 48)
        self.viaje("90000003", "TR20", "BA15", 5)  # el último: ese se propone
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guía a Tunuyán", 60))
        p = self.estado.d["pedidos"][f"{CHOFER}:60"]
        self.assertEqual((p["tractor"], p["batea"], p["estado"]), ("TR20", "BA15", "confirmar"))
        self.assertIn("conjunto de su último viaje", self.tg.a(CHOFER)[-1]["texto"])
        self.assertEqual(self.sis.creadas, [])  # una suposición nunca sale sin confirmar

    def test_el_tractor_es_del_que_lo_manejo_ultimo(self):
        # En la flota el TR20 es de 90000001, pero los últimos viajes los hizo 90000003
        self.viaje("90000001", "TR20", "BA20", 72)
        self.viaje("90000003", "TR20", "BA20", 3)
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guía a San Martín TR20 BA20", 61))
        self.assertEqual(len(self.sis.creadas), 1)  # es "suyo": sale directo, sin «suele ir con»
        self.assertEqual(self.bot._tractores_probables("90000001"), [])  # ya no se lo propone al de antes

    def test_sin_historial_usa_la_flota(self):
        self.assertEqual(self.bot._chofer_probable("TR20")["dni"], "90000001")


class TestCargaRapida(unittest.TestCase):
    """Pedido de Marcelo (11/11): cargar choferes, tractores, bateas, direcciones y canteras de un saque."""
    setUp, tearDown, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.alta

    def ultimo(self):
        return self.tg.a(ADMIN)[-1]["texto"]

    def test_lista_de_choferes_quedan_con_el_alta(self):
        self.bot.procesar(msg(ADMIN, "/Equipo/Choferes\n14256389 Pepe Honguito\nJuana Perez 20.111.222\nsolo nombre"))
        texto = self.ultimo()
        self.assertIn("✅ 2 choferes cargados", texto)
        self.assertIn("• 14256389 PEPE HONGUITO", texto)
        self.assertIn("solo nombre → falta el DNI", texto)
        self.assertIn("en condiciones de pedir guías", texto)
        self.bot.procesar(msg(CHOFER, "/alta 20111222"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "20111222")
        self.bot.procesar(msg(ADMIN, "/Equipo/Choferes"))  # sola, la lista con DNI + nombre
        self.assertIn("• 14256389 PEPE HONGUITO · sin tractor · alta lista, falta su /alta", self.ultimo())
        self.bot.procesar(msg(ADMIN, "/deshacer"))  # la lista entera
        self.assertIn("la lista de 2", self.ultimo())
        self.assertFalse(any(c["dni"] == "14256389" for c in self.bot.flota["choferes"]))

    def test_lista_de_tractores_y_bateas(self):
        self.bot.procesar(msg(ADMIN, "/Flota/Tractores\nTR40 AC999ZZ 3\nTR41 AC998ZZ"))
        self.assertEqual(self.bot.flota["tractores"]["TR40"]["dominio"], "AC999ZZ")
        self.assertNotIn("TR41", self.bot.flota["tractores"])
        self.assertIn("TR41 AC998ZZ → faltan los ejes", self.ultimo())
        self.bot.procesar(msg(ADMIN, "/flota bateas\nBA30 AB300CD 3\nBA31 AB301CD 2"))
        self.assertEqual((self.bot.flota["bateas"]["BA31"], self.bot.flota["ejes_bateas"]["BA31"]), ("AB301CD", 2))
        self.bot.procesar(msg(ADMIN, "/Flota/Tractores"))
        self.assertIn("TR40 (AC999ZZ)", self.ultimo())

    def test_pedido_de_marcelo_con_chofer_nuevo(self):
        self.bot.procesar(msg(ADMIN, "/alta 90000001"))  # Marcelo vinculado como chofer, como en la realidad
        self.bot.procesar(msg(ADMIN, "guia a San Martin, Pepe Honguito 14256389 TR32 BA20", 70))
        self.assertIn({"nombre": "PEPE HONGUITO", "dni": "14256389"}, self.bot.flota["choferes"])
        self.assertIn("14256389", self.estado.d["altas_listas"])
        p = self.estado.d["pedidos"][f"{ADMIN}:70"]
        self.assertEqual((p["dni"], p["tractor"], p["batea"]), ("14256389", "TR32", "BA20"))

    def test_un_chofer_no_carga_choferes_en_su_pedido(self):
        self.alta("90000003")
        self.bot.procesar(msg(CHOFER, "guia a San Martin, Pepe Honguito 14256389 TR32 BA20", 71))
        self.assertFalse(any(c["dni"] == "14256389" for c in self.bot.flota["choferes"]))

    def test_direccion_nueva(self):
        self.bot.procesar(msg(ADMIN, "/direcciones Obra Maipú; Ruta 60 Km 5, Maipú"))
        lugar = self.bot.flota["lugares"]["obra_maipu"]
        self.assertEqual((lugar["depto"], lugar["direccion"]), ("Maipú", "Ruta 60 Km 5, Maipú, Mendoza"))
        self.assertIn("✅ Dirección cargada: Obra Maipú", self.ultimo())
        self.assertEqual(interpretar("guia a obra maipu TR21 BA15", self.bot.flota).destino, "obra_maipu")
        self.bot.procesar(msg(CHOFER, "/direcciones Otra; Calle 1, Maipú"))  # un chofer solo las ve
        self.assertNotIn("otra", self.bot.flota["lugares"])

    def test_cantera_cargada_entra_sin_aprobar(self):
        self.bot.procesar(msg(ADMIN, "/cantera Frettes Hnos S.A cuit 30-6458975-5"))
        self.assertIn("no es válido", self.ultimo())  # 10 números: le falta uno
        self.bot.procesar(msg(ADMIN, "/cantera 30-71234567-1 Piedras Zonda S.A."))
        self.assertIn("✅ Cantera cargada: PIEDRAS ZONDA S.A.", self.ultimo())
        self.assertEqual(interpretar("guia de piedras zonda a tunuyan", self.bot._flota_con_canteras()).cantera, "piedras")
        self.bot.procesar(msg(5000, "/alta 30-71234567-1 PIEDRAS ZONDA S.A."))
        self.assertIn("Desde ahora te llegan acá los pedidos", self.tg.a(5000)[-1]["texto"])
        self.assertEqual(self.estado.d["canteras"]["piedras"]["uid"], 5000)


class TestInvitaciones(unittest.TestCase):
    """Link personal (no vence, un solo uso, /invitar lo renueva), botón de Telegram, empresa, QR,
    aviso en el grupo y recordatorio de los que no entraron."""
    setUp, tearDown, alta = TestFlujo.setUp, TestFlujo.tearDown, TestFlujo.alta

    def link(self, mensaje):
        import urllib.parse as up
        boton = mensaje["botones"][0][0][1]
        self.assertTrue(boton.startswith("https://t.me/share/url?"))
        url = up.parse_qs(up.urlparse(boton).query)["url"][0]
        self.assertTrue(url.startswith("https://t.me/guias_bot?start="))
        return url.rsplit("=", 1)[1]

    def test_link_personal_da_el_alta_con_un_toque(self):
        self.bot.procesar(msg(ADMIN, "/Equipo/Choferes\n14256389 Pepe Honguito\n20111222 Juana Perez"))
        mensaje = self.tg.a(ADMIN)[-1]
        self.assertEqual(len(mensaje["botones"]), 2)
        codigo = self.link(mensaje)
        self.assertNotIn("14256389", codigo)  # el código no es el DNI
        self.bot.procesar(msg(CHOFER, f"/start {codigo}"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "14256389")
        self.assertIn("ya podés pedirnos guías a HORMISERV SRL", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(msg(3000, f"/start {codigo}"))  # un solo uso
        self.assertIn("ya se usó", self.tg.a(3000)[-1]["texto"])
        self.assertNotIn("3000", self.estado.d["choferes"])

    def test_invitar_renueva_el_link(self):
        self.bot.procesar(msg(ADMIN, "/chofer 14256389 Pepe Honguito"))
        viejo = self.link(self.tg.a(ADMIN)[-1])
        self.bot.procesar(msg(ADMIN, "/invitar Honguito"))
        nuevo = self.link(self.tg.a(ADMIN)[-1])
        self.assertNotEqual(viejo, nuevo)
        self.bot.procesar(msg(CHOFER, f"/start {viejo}"))
        self.assertNotIn(str(CHOFER), self.estado.d["choferes"])
        self.bot.procesar(msg(CHOFER, f"/start {nuevo}"))
        self.assertEqual(self.estado.d["choferes"][str(CHOFER)], "14256389")

    def test_choferes_de_otra_empresa(self):
        self.bot.procesar(msg(ADMIN, "/Equipo/Choferes Transportes Perez\n14256389 Pepe Honguito"))
        self.assertIn("1 choferes de Transportes Perez cargados", self.tg.a(ADMIN)[-1]["texto"])
        self.bot.procesar(msg(CHOFER, "/alta 14256389"))
        self.assertIn("como chofer de Transportes Perez", self.tg.a(CHOFER)[-1]["texto"])
        self.bot.procesar(msg(ADMIN, "/flota choferes"))
        lista = self.tg.a(ADMIN)[-1]["texto"]
        self.assertTrue(lista.startswith("HORMISERV SRL:"))
        self.assertIn("TRANSPORTES PEREZ:\n• 14256389 PEPE HONGUITO", lista)

    def test_qr_sin_vencimiento(self):
        self.bot.procesar(msg(ADMIN, "/qr"))
        chat, url, titulo = self.tg.fotos[-1]
        self.assertIn("https%3A%2F%2Ft.me%2Fguias_bot%3Fstart%3Dalta", url)
        self.assertIn("No vence", titulo)
        self.bot.procesar(msg(CHOFER, "/start alta"))  # el QR abre el bot con la ayuda de siempre
        self.assertIn("/alta y tu DNI", self.tg.a(CHOFER)[-1]["texto"])

    def test_aviso_en_el_grupo(self):
        self.estado.d["grupos"].append(-100)
        self.bot.procesar(msg(ADMIN, "/Equipo/Choferes\n14256389 Pepe Honguito\n20111222 Juana Perez"))
        grupo = self.tg.a(ADMIN)[-1]["botones"][-1][0]
        self.assertEqual(grupo[0], "📢 Avisar en el grupo")
        self.bot.procesar(boton(ADMIN, grupo[1]))
        self.assertIn("Bienvenidos Pepe Honguito, Juana Perez", self.tg.a(-100)[-1]["texto"])
        self.bot.procesar(boton(ADMIN, grupo[1]))  # una sola vez
        self.assertEqual(len(self.tg.a(-100)), 1)

    def test_recordatorio_de_los_que_no_entraron(self):
        self.bot.procesar(msg(ADMIN, "/chofer 14256389 Pepe Honguito"))
        self.estado.d["altas_listas"]["14256389"] = (datetime.now(G.ART) - timedelta(days=3)).isoformat()
        self.assertEqual(self.bot._sin_alta()[1], "• Pepe Honguito → /invitar 14256389")


class TestEmpresaEsDato(unittest.TestCase):
    """El nombre de la empresa sale de flota["empresa"]: el código no nombra a ningún cliente."""

    def bot_con(self, empresa):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        flota = dict(FLOTA)
        if empresa is None:
            flota.pop("empresa", None)
        else:
            flota["empresa"] = empresa
        tg = FakeTG()
        bot = Bot(tg, FakeSistema(), flota, Estado(Path(self.tmp.name) / "estado.json"), ADMIN, emitir=True)
        return bot, tg

    def test_otra_empresa(self):
        bot, tg = self.bot_con({"nombre": "RIPIERA EJEMPLO SA", "cuit": "30-71234567-1"})
        bot.procesar(msg(3000, "/start"))
        self.assertIn("RIPIERA EJEMPLO SA", tg.a(3000)[-1]["texto"])
        self.assertEqual(bot._cuit_empresa(), " (CUIT 30-71234567-1)")

    def test_sin_empresa_no_inventa_nombre(self):
        bot, tg = self.bot_con(None)
        bot.procesar(msg(3000, "/start"))
        self.assertIn("la empresa", tg.a(3000)[-1]["texto"])
        self.assertEqual(bot._cuit_empresa(), "")

    def test_el_codigo_no_nombra_clientes(self):
        codigo = (Path(__file__).resolve().parent.parent / "bot").glob("*.py")
        for f in codigo:
            self.assertNotIn("hormiserv", f.read_text(encoding="utf-8").lower(), f.name)
