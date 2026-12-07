"""Uso:
  python -m bot              procesa lo pendiente en Telegram y termina (GitHub Actions)
  python -m bot --continuo   queda escuchando (PC o servidor siempre prendido)
  python -m bot --red        solo prueba si el sitio de guías responde (sin credenciales)
  python -m bot --pdf <ID>   solo manda al admin el PDF de esa guía (prueba del adjunto)

Variables (GitHub Secrets o archivo .env): TELEGRAM_TOKEN, ADMIN_CHAT_ID,
GUIAS_EMAIL, GUIAS_PASSWORD; opcionales EMITIR (0/1), ESTADO_PATH,
ENSAYO (1 = una guía diferida que se edita en cada prueba), ENSAYO_DIFERIDO_MIN,
GH_TOKEN y GITHUB_REPOSITORY (para anotar los /mejora como issues).
"""
import os
import sys
import time
from pathlib import Path

from .aviso_app import desde_entorno
from .flujo import Bot, Estado
from .github import GitHub
from .pedidos import cargar_flota
from .sistema import ErrorSistema, Sistema
from .telegram import Telegram

RAIZ = Path(__file__).resolve().parent.parent

# Después de contestar, la corrida sigue escuchando a Telegram un rato: así el "Sí, es así" del chofer o la
# respuesta a una pregunta se atienden al instante, sin esperar que el despertador arranque otra corrida
# (eso tarda 30 a 90 segundos cada vez). Sin ningún mensaje en la corrida, termina enseguida.
SEGUIR_ESCUCHANDO = 75   # segundos de silencio antes de terminar
TOPE_CORRIDA = 200       # segundos como máximo escuchando (el workflow corta a los 5 minutos)

# Si el bot estuvo parado (ej. GitHub sin minutos del 05 al 07/12/2026), los mensajes esperan en la cola. Uno
# que esperó más que esto ya no se atiende (el viaje probablemente ya salió): se le avisa al chofer que lo
# pida de nuevo. Los botones no se miran: su fecha es la del mensaje del bot, no la del toque.
VIEJO_HORAS = 12
AVISO_VIEJO = ("⚠️ Este pedido me llegó cuando el bot estaba parado y ya tiene más de {h} horas, así que no lo "
               "proceso. Si todavía necesitás la guía, pedila de nuevo.")


def es_viejo(u, ahora=None):
    m = u.get("message") or {}
    fecha = m.get("date")
    return isinstance(fecha, int) and (ahora if ahora is not None else time.time()) - fecha > VIEJO_HORAS * 3600


def descartar_viejo(tg, u):
    m = u["message"]
    if (m.get("chat") or {}).get("type") != "private":
        return  # en un grupo no se contesta: el pedido viejo de otro no le importa a nadie
    try:
        tg.enviar(m["chat"]["id"], AVISO_VIEJO.format(h=VIEJO_HORAS), responder_a=m.get("message_id"))
    except Exception as e:  # noqa: BLE001
        print(f"No pude avisar del pedido viejo {u['update_id']}: {e}", file=sys.stderr)


def cargar_env(ruta=RAIZ / ".env"):
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        clave, sep, valor = linea.strip().partition("=")
        if sep and not clave.startswith("#"):
            os.environ.setdefault(clave.strip(), valor.strip().strip('"'))


def requerida(nombre):
    valor = os.environ.get(nombre, "").strip()
    if not valor:
        sys.exit(f"Falta la variable {nombre} (GitHub Secret o .env).")
    return valor


def main(args):
    cargar_env()
    if "--red" in args:
        try:
            print("Sitio de guías OK, versión:", Sistema("", "").version())
        except ErrorSistema as e:
            sys.exit(f"Sitio de guías NO responde desde acá: {e}")
        return

    estado = Estado(os.environ.get("ESTADO_PATH") or RAIZ / "estado" / "estado.json")
    # COLA_URL + COLA_CLAVE: los mensajes llegan por el webhook al Worker de Cloudflare y se leen de su cola.
    # Sin ellas, el bot lee Telegram directo (getUpdates), como antes.
    cola = (os.environ.get("COLA_URL", "").strip(), os.environ.get("COLA_CLAVE", "").strip())
    tg = Telegram(requerida("TELEGRAM_TOKEN"), cola=cola if all(cola) else None)
    gh_token, repo = os.environ.get("GH_TOKEN", "").strip(), os.environ.get("GITHUB_REPOSITORY", "").strip()
    github = GitHub(gh_token, repo) if gh_token and repo else None  # para /mejora
    bot = Bot(tg, Sistema(requerida("GUIAS_EMAIL"), requerida("GUIAS_PASSWORD")), cargar_flota(), estado,
              requerida("ADMIN_CHAT_ID"), emitir=os.environ.get("EMITIR") == "1",
              ensayo=os.environ.get("ENSAYO") == "1",
              diferido_min=int(os.environ.get("ENSAYO_DIFERIDO_MIN") or 60), github=github,
              aviso_app=desde_entorno(os.environ))  # APP_URL + APP_CLAVE: avisa cada guía a la app de equipos (opcional)
    bot.cargar_menu()  # el menú de comandos de Telegram, solo si cambió
    if "--pdf" in args:  # prueba: manda al admin el PDF de una guía ya emitida (python -m bot --pdf <ID>)
        gid = args[args.index("--pdf") + 1]
        enviado = bot.mandar_pdf(bot.admin, gid, f"Guía {gid} (prueba de PDF)")
        if not enviado:
            sys.exit(f"El PDF de la guía {gid} NO llegó a Telegram (el motivo está arriba).")
        doc = enviado.get("document") or {}
        print(f"PDF de la guía {gid} enviado al admin: {doc.get('file_name')} ({doc.get('file_size')} bytes)")
        return
    bot.revisar_colgados()
    bot.reintentar_pendientes()  # pedidos que esperan a que vuelva la página de Minería
    bot.resumen_diario()       # una vez por día, de las 19 en adelante
    borrados = estado.podar()  # el estado entero viaja al Worker de Cloudflare en cada corrida
    if borrados:
        print(f"Pedidos viejos borrados del estado: {borrados}", file=sys.stderr)
    continuo = "--continuo" in args
    inicio = ultimo = time.monotonic()
    hubo = False
    viejos = 0
    while True:
        try:
            updates = tg.novedades(estado.d["offset"], espera=50 if continuo else (20 if hubo else 0))
        except RuntimeError as e:  # HTTP 409: otro getUpdates al mismo tiempo; lo que quede lo toma la próxima
            if "HTTP 409" not in str(e) or not hubo:
                raise
            print(f"Telegram cortó la escucha: {e}", file=sys.stderr)
            break
        if updates and not hubo:
            bot.medir_demora(updates)  # si el primer mensaje esperó mucho, el despertador falló
        for u in updates:
            # El offset avanza antes de procesar: si algo falla, el mensaje no se reprocesa en bucle.
            estado.d["offset"] = u["update_id"] + 1
            estado.guardar()
            if es_viejo(u):
                viejos += 1
                descartar_viejo(tg, u)
                continue
            try:
                bot.procesar(u)
            except Exception as e:  # noqa: BLE001 - un pedido roto no frena al resto
                print(f"Error procesando update {u['update_id']}: {type(e).__name__}: {e}", file=sys.stderr)
                try:
                    tg.enviar(bot.admin, f"⚠️ Error interno procesando un mensaje: {type(e).__name__}: {e}")
                except Exception:  # noqa: BLE001
                    pass
            estado.guardar()
        if updates:
            hubo, ultimo = True, time.monotonic()
        if not continuo:
            ahora = time.monotonic()
            if not hubo or ahora - ultimo >= SEGUIR_ESCUCHANDO or ahora - inicio >= TOPE_CORRIDA:
                break
            continue
        if not updates:
            time.sleep(1)
    if viejos:
        try:
            tg.enviar(bot.admin, f"ℹ️ Descarté {viejos} mensaje(s) de hace más de {VIEJO_HORAS} h (el bot estuvo "
                                 "parado); a los choferes en privado les pedí que repitan el pedido.")
        except Exception:  # noqa: BLE001
            pass
    # Pedir novedades con el offset nuevo le confirma a Telegram lo procesado (si se cortó por el tope, falta).
    if hubo and not continuo:
        try:
            tg.novedades(estado.d["offset"], espera=0)
        except Exception as e:  # noqa: BLE001 - si no se confirma, la próxima corrida lo hace
            print(f"No pude confirmar lo leído: {e}", file=sys.stderr)
    # Señal para el despertador de Cloudflare: si quedan pedidos esperando a la página de Minería, el
    # workflow marca el paso "Quedan guias para reintentar" y el Worker vuelve a arrancar el bot en minutos.
    marca = Path(estado.ruta).parent / "reintentar"
    if bot.hay_reintentos():
        marca.parent.mkdir(parents=True, exist_ok=True)
        marca.write_text("1", encoding="utf-8")
    elif marca.exists():
        marca.unlink()


if __name__ == "__main__":
    main(sys.argv[1:])
