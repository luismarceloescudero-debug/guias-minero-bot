# Mapa del código

| Archivo | Qué hace |
|---|---|
| `bot/__main__.py` | Entrada: `python -m bot` (una pasada, Actions), `--continuo` (PC), `--red` (prueba de red) |
| `bot/flujo.py` | Estado persistente y lógica: menú de comandos (uno por ayudante), permisos de ayudantes (`/permiso`), `/mejora`, altas de propios, altas, pedidos, confirmación del conjunto, consultas al admin, emisión, grupos, pedidos a canteras de terceros y reenvío de su respuesta, avisos al chofer cuando una guía se traba, resumen del día y control del despertador |
| `bot/pedidos.py` | Interpreta el texto del chofer (destino, origen, TR/BA, patentes, Frettes) y la regla de pesos |
| `bot/guia.py` | Busca guías anteriores para copiar, arma la guía nueva, la valida y arma el resumen |
| `bot/sistema.py` | Cliente de la API del sistema de guías (login, listar, crear, camiones, cargas) |
| `bot/telegram.py` | Cliente mínimo de la Bot API de Telegram (mensajes, PDF, botones, menú de comandos) |
| `bot/github.py` | Cliente mínimo de GitHub: crea los issues de `/mejora` |
| `datos/flota.json` | Flota real (fuera de git; secreto `FLOTA_JSON`) |
| `datos/flota.ejemplo.json` | Misma estructura con DNIs inventados (tests) |
| `.github/workflows/bot.yml` | Corre el bot (lo arranca el despertador; respaldo cada hora) y trae y guarda el estado en el Worker de Cloudflare (`/estado`) |
| `.github/workflows/tests.yml` | Tests en cada PR |
| `arrancar-pc.ps1` | Corre el bot en la PC escuchando sin pausa |
| `tests/test_bot.py` | Tests del intérprete, del armado de guías y del flujo completo con dobles |
| `docs/marca/` | Avatar del bot, foto del grupo y el script que los dibuja |
| `docs/tutorial/hacer_videos.py` | Arma los videos tutoriales de choferes y de Marcelo (voz argentina, ffmpeg) |
| `docs/tutorial/escenario.html` | Dibujo de los videos: el mismo del flyer, filmado con Playwright |
| `cloudflare/` | Despertador: Worker que cada minuto arranca el bot si hay mensajes en Telegram (y sus tests) |
| `docs/plan-escalado.md` | Plan (no construido) para ofrecer el bot a otras canteras: auditoría, Minería, mercado, arquitectura multi-empresa, arreglos 24/7, base legal y de multas, datos |
