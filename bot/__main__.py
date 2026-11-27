"""Uso:
  python -m bot              procesa lo pendiente en Telegram y termina (GitHub Actions)
  python -m bot --continuo   queda escuchando (PC o servidor siempre prendido)
  python -m bot --red        solo prueba si el sitio de guías responde (sin credenciales)
  python -m bot --pdf <ID>   solo manda al admin el PDF de esa guía (prueba del adjunto)

Variables (GitHub Secrets o archivo .env): TELEGRAM_TOKEN, ADMIN_CHAT_ID,
GUIAS_EMAIL, GUIAS_PASSWORD; opcionales EMITIR (0/1), MAX_GUIAS_DIA, ESTADO_PATH,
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
    tg = Telegram(requerida("TELEGRAM_TOKEN"))
    gh_token, repo = os.environ.get("GH_TOKEN", "").strip(), os.environ.get("GITHUB_REPOSITORY", "").strip()
    github = GitHub(gh_token, repo) if gh_token and repo else None  # para /mejora
    bot = Bot(tg, Sistema(requerida("GUIAS_EMAIL"), requerida("GUIAS_PASSWORD")), cargar_flota(), estado,
              requerida("ADMIN_CHAT_ID"), emitir=os.environ.get("EMITIR") == "1",
              max_dia=int(os.environ.get("MAX_GUIAS_DIA") or 15), ensayo=os.environ.get("ENSAYO") == "1",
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
    bot.revisar_despertador()  # avisa si estuvo mucho sin correr (despertador de Cloudflare caído)
    bot.resumen_diario()       # una vez por día, de las 19 en adelante
    borrados = estado.podar()  # el estado entero se empuja a la rama `estado` en cada corrida
    if borrados:
        print(f"Pedidos viejos borrados del estado: {borrados}", file=sys.stderr)
    continuo = "--continuo" in args
    while True:
        updates = tg.novedades(estado.d["offset"], espera=50 if continuo else 0)
        for u in updates:
            # El offset avanza antes de procesar: si algo falla, el mensaje no se reprocesa en bucle.
            estado.d["offset"] = u["update_id"] + 1
            estado.guardar()
            try:
                bot.procesar(u)
            except Exception as e:  # noqa: BLE001 - un pedido roto no frena al resto
                print(f"Error procesando update {u['update_id']}: {type(e).__name__}: {e}", file=sys.stderr)
                try:
                    tg.enviar(bot.admin, f"⚠️ Error interno procesando un mensaje: {type(e).__name__}: {e}")
                except Exception:  # noqa: BLE001
                    pass
            estado.guardar()
        if not updates and not continuo:
            break
        if not updates:
            time.sleep(1)
    # Pedir novedades con el offset nuevo ya le confirmó a Telegram lo procesado.


if __name__ == "__main__":
    main(sys.argv[1:])
