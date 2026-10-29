# guias-minero-bot

Bot de Telegram que emite las guías de transporte de minerales de Hormiserv en
[transporteminero.mendoza.gov.ar](https://transporteminero.mendoza.gov.ar/concesionario).
Los choferes piden la guía (en privado o en el grupo), el bot confirma el conjunto, la emite copiando
la última guía del tractor (con todos los datos del viaje corregidos) y responde con el link.
Si el retiro es en una cantera de terceros (Frettes u otra), el bot le pide la guía a esa cantera
y le reenvía al chofer lo que conteste.

Diseño completo: [docs/diseno.md](docs/diseno.md) · Mapa del código: [docs/mapa.md](docs/mapa.md)

## Dónde corre

En **GitHub Actions** (la nube de GitHub): no depende de ninguna PC prendida. Revisa Telegram cada
15 min, lunes a sábado de 7 a 19:45 (`.github/workflows/bot.yml`). El estado (choferes, canteras,
grupos, pedidos) se guarda en la rama `estado`. `arrancar-pc.ps1` existe solo como alternativa.

## Puesta en marcha (una sola vez)

1. **Crear el bot**: en Telegram, `@BotFather` → `/newbot` → nombre y usuario → guardá el token.
   Para que lea el grupo: `@BotFather` → `/setprivacy` → elegí el bot → **Disable**.
2. **Tu ID**: escribile a `@userinfobot`; el número que te da es tu `ADMIN_CHAT_ID`.
3. **Credenciales** en la web del repo: Settings → Secrets and variables → Actions →
   **New repository secret**, uno por uno:

   | Nombre | Valor |
   |---|---|
   | `TELEGRAM_TOKEN` | el token de BotFather |
   | `ADMIN_CHAT_ID` | tu ID de `@userinfobot` |
   | `GUIAS_EMAIL` | el usuario (email) con que entrás al sistema de guías |
   | `GUIAS_PASSWORD` | la clave del sistema de guías |

   La URL del sistema ya está en el código. `FLOTA_JSON` ya está cargado. Un secreto no se puede
   volver a leer (ni vos ni nadie): para cambiar la clave, se carga de nuevo con el mismo nombre.
4. **Encender**: Actions → `bot` → **Enable workflow** → **Run workflow**.
5. **Probar** (todo con tu número, en modo prueba, sin emitir nada):
   - `/prueba` → hace login en el sistema y cuenta las guías de la semana.
   - `/alta <DNI de un chofer de la lista>` → hacés de chofer (sin aprobación).
   - `guía a San Martín TR21 BA15` → te muestra la guía armada (🧪 MODO PRUEBA, no se guarda).
   - `/cantera Frettes` → hacés de Frettes; después `guía de Frettes a Tunuyán TR14 BA09`,
     respondé sobre el pedido que te llega con un link cualquiera y mirá cómo vuelve al "chofer".
6. **Pasar a emitir**: con las guías de prueba bien, Settings → Variables → `EMITIR` = `1`.

## Sumar gente

- **Choferes**: abren el bot, `/alta <DNI>`, vos aprobás con un botón. El DNI tiene que estar en
  `datos/flota.json`.
- **Grupo**: creá el grupo, agregá al bot y escribí `/grupo` ahí (solo vale si lo mandás vos). En el
  grupo el bot solo toma los mensajes que dicen "guía" (o una cantera) y no contesta el resto de la
  charla. El `/alta` se manda por privado.
- **Frettes y otras canteras**: abren el bot y mandan `/cantera Frettes`; vos aprobás. Desde ahí les
  llegan los pedidos y lo que respondan sobre cada uno (link, PDF o foto) se le pasa al chofer.
  Para una cantera nueva, agregala en `datos/flota.json` → `canteras` (nombre y cómo la escriben
  los choferes) y volvé a cargar el secreto: `gh secret set FLOTA_JSON < datos/flota.json`.
- Vos (admin): `/estado`, `/pausa`, `/seguir`, `/prueba`, y botones Emitir / Cancelar en las consultas.

## Datos

`datos/flota.json` (tractores, bateas, choferes con DNI, lugares, canteras) **no se sube a git**.
En el repo está `datos/flota.ejemplo.json` con DNIs inventados, que usan los tests.

## Tests

```bash
python -m unittest discover -s tests -t .
```
