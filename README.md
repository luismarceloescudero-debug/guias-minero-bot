# guias-minero-bot

Bot de Telegram que emite las guías de transporte de minerales de Hormiserv en
[transporteminero.mendoza.gov.ar](https://transporteminero.mendoza.gov.ar/concesionario).
Los choferes piden la guía al bot, el bot confirma el conjunto, la emite copiando la última guía
del tractor (con todos los datos del viaje corregidos) y responde con el link de descarga.

Diseño completo: [docs/diseno.md](docs/diseno.md) · Mapa del código: [docs/mapa.md](docs/mapa.md)

## Puesta en marcha (una sola vez)

1. **Crear el bot**: en Telegram, hablale a `@BotFather` → `/newbot` → guardá el token.
2. **Tu ID**: escribile a `@userinfobot` en Telegram; el número que te da va en `ADMIN_CHAT_ID`.
   Escribile también `/start` a tu bot, para que pueda mandarte mensajes.
3. **Secretos del repo** (Settings → Secrets and variables → Actions, o con `gh`):

   ```bash
   gh secret set TELEGRAM_TOKEN
   gh secret set ADMIN_CHAT_ID
   gh secret set GUIAS_EMAIL
   gh secret set GUIAS_PASSWORD
   gh secret set FLOTA_JSON < datos/flota.json
   ```

   `gh secret set` pide el valor sin mostrarlo. La clave no queda en ningún archivo.
4. **Probar**: `gh workflow enable bot.yml` (quedó desactivado hasta tener los secretos) y
   Actions → `bot` → Run workflow (primero con "Solo probar si el sitio responde").
   Después mandale `/prueba` al bot: hace login y cuenta las guías de la semana.
5. **Pasar a emitir**: cuando las guías de prueba que te muestra el bot estén bien,
   creá la variable `EMITIR=1` (Settings → Variables), o `gh variable set EMITIR --body 1`.

## Uso

- Chofer: `/alta <DNI>` (vos lo aprobás con un botón) y después pide en lenguaje común:
  `guía a San Martín`, `de ripiera a godoy cruz TR21 BA15`, `guia vl11 a tunuyan`.
- Retiro de Frettes (`guía de Frettes a Tunuyán TR14 BA09`): el bot le pide la guía a Frettes.
  Cargá el contacto en `datos/flota.json` → `frettes`: `telegram_id` (Frettes le manda `/id` al bot)
  y/o `whatsapp` (con código de país, ej. `5492615551234`), y volvé a cargar el secreto `FLOTA_JSON`.
- Vos (admin): `/estado`, `/pausa`, `/seguir`, `/prueba`, y botones Emitir / Cancelar en las consultas.

## Dónde corre

- **GitHub Actions** cada 15 min, lunes a sábado de 7 a 19:45 (`.github/workflows/bot.yml`).
  El estado (choferes, pedidos) se guarda en la rama `estado`.
- **PC** (respuesta inmediata): copiar `.env.example` a `.env`, completar y correr `arrancar-pc.ps1`.
  Si lo usás, desactivá el workflow `bot` en Actions: los dos no pueden correr a la vez.

## Datos

`datos/flota.json` (tractores, bateas, choferes con DNI, lugares) **no se sube a git**. En el repo
está `datos/flota.ejemplo.json` con DNIs inventados, que usan los tests. Si cambia la flota,
editá `datos/flota.json` y volvé a cargar el secreto `FLOTA_JSON`.

## Tests

```bash
python -m unittest discover -s tests -t .
```
