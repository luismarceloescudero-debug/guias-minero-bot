# Diseño: bot de guías de transporte minero

Fecha: 29/10/2026. Reemplaza el flujo semiautomático WhatsApp Web + Claude en Chrome
(skill `guias-transporte-minero`) por un bot de Telegram que emite las guías solo.

## Decisiones (de Marcelo)

- Los choferes piden la guía **por Telegram** (al bot, en privado).
- El bot **emite solo** cuando todo cierra con las tablas y el chofer confirmó el conjunto.
  Lo raro (chofer, destino u origen desconocido, Frettes, duplicados) se lo consulta a Marcelo.
- Servidor: **GitHub Actions** en un repo privado; si el sitio bloquea las IP de GitHub o anda
  mal, el mismo script corre en la PC (`python -m bot --continuo`).

## Cómo habla con el sistema

`transporteminero.mendoza.gov.ar` es una app Angular con API JSON (relevado del bundle público):

| Acción | Llamada |
|---|---|
| Login | `POST /login {email, password}` → `{token, user}`; el token es un JWT con `_id` del usuario |
| Autenticación | header `x-access-token: <token>` |
| Listar guías | `GET /guia?concesionario=<id>&fecha3=AAAA-MM-DD&fecha4=AAAA-MM-DD` |
| Crear guía | `POST /guia {guia, autor: <id usuario>}` → `{_id}` |
| Camiones propios | `GET /camion` |
| Límites por ejes | `GET /config/cargas` → `[{nEjes, carga}]` |
| Link para el chofer | `https://transporteminero.mendoza.gov.ar/guiadownload/<_id>` |

"Copiar" en la web hace `_id = ""`, fecha y hora nuevas y borra `createdAt`. El bot hace lo mismo
con la última guía del tractor y después **pisa todos los campos del viaje** (nunca deja los de la
copia): camión, ejes, conductor, origen, destino, tara, neto, bruto, fecha y hora.

- **Origen**: se toma de la última guía con esa dirección de origen (trae mina y mineral).
- **Destino**: la dirección se toma de la última guía a ese destino (mejor una que ya tenga bien el
  departamento). **Provincia y departamento salen de `flota.lugares`**, nunca de la copia: el 29/10
  la última guía a San Martín tenía departamento "Godoy Cruz" arrastrado de copia en copia. Antes de
  emitir se valida provincia, departamento y que la dirección corresponda al destino. Si nunca se emitió una guía a ese
  destino, el bot no inventa: consulta a Marcelo.

## Flujo

1. Chofer nuevo: `/alta <DNI>`. Si el DNI está en `datos/flota.json`, Marcelo lo aprueba con un botón.
2. Pedido ("guía a San Martín", "de ripiera a godoy cruz TR21 BA15").
   - Retiro en una cantera de terceros ("de fretes", y las que se agreguen en `flota.canteras`):
     no se emite, la guía la hace la cantera. Se confirma el conjunto igual que siempre y el bot le
     pide la guía con la línea `TRACTOR - BATEA - EJES - CHOFER - DNI - DESTINO`. La cantera se
     conecta sola con `/alta <CUIT> <razón social>` (se valida el CUIT y Marcelo aprueba;
     sus alias salen de la razón social, sin palabras que nombren destinos); lo que responda sobre ese mensaje (link,
     PDF o foto) se le reenvía al chofer. Si no está conectada y tiene `whatsapp` en la flota, el
     chofer recibe un link `wa.me` con el mensaje escrito; si no, se avisa a Marcelo.
   - Telegram identifica por cuenta, no por número: un bot no puede escribirle a un teléfono, la
     persona tiene que abrir el bot una vez.
   - Grupo: solo los que Marcelo habilita con `/grupo`. Se toman los mensajes con "guía" o con una
     cantera; el resto de la charla se ignora. Los botones solo los puede tocar quien corresponde.
   - Pruebas con un solo teléfono: Marcelo puede darse `/alta` como chofer (DNI o CUIL) y como
     cantera (CUIT y razón social) sin aprobación.
   - El chofer de la guía es el que nombra el pedido (nombre, apellido o DNI); si no nombra a nadie,
     el dueño de la cuenta. Sin TR/BA se usa el conjunto habitual de ese chofer o se pregunta.
   - **Pedido completo** (TR, BA y destino, sin avisos, y el chofer nombrado o el propio chofer pidiendo con un
     tractor que no es de otro): se emite directo. **Con pocos
     datos** se confirma antes de emitir (o de pedirla a una cantera): chofer con DNI, conjunto con
     dominios y ejes, origen → destino, con botones Sí / Otro chofer / Otro conjunto. Si el tractor es el
     habitual de otro chofer, se avisa y se ofrece "Va <ese chofer>". Caso real del 29/10: la cuenta
     estaba como Antonio Aloise, se pidió "guía a San Martín TR20 BA20" (conjunto de Willian Villegas)
     y se emitió a nombre de Aloise sin preguntar.
   - Después de emitir, **siempre** se le manda al que pidió el resumen completo con el link.
3. Antes de guardar se valida: ejes ↔ tara/neto/bruto, batea dada de baja, patentes, DNI,
   fecha y hora de hoy y que no haya una guía del mismo tractor en los últimos 30 min.
4. Se responde al mensaje del chofer con el link y a Marcelo con el resumen.

## Seguridad

- Credenciales y token del bot **solo en GitHub Secrets** (o `.env` local, ignorado por git).
- `EMITIR=0` (por defecto): modo prueba, arma la guía y se la muestra a Marcelo sin guardarla.
- `/pausa` y `/seguir` (solo Marcelo) frenan y retoman la emisión automática.
- Idempotencia: el pedido pasa a `emitiendo` antes del POST; si una corrida se corta ahí, no se
  reintenta solo: se consulta a Marcelo.
- La flota real (DNIs de choferes) **no se sube a git**: va en el secreto `FLOTA_JSON`; el repo
  tiene `datos/flota.ejemplo.json` con DNIs inventados. El repo es **privado** porque la rama
  `estado` guarda los pedidos (con DNI) y los IDs de Telegram de los choferes.

## Estado

`estado/estado.json`: offset de Telegram, choferes dados de alta, pedidos pendientes y emitidos.
En Actions se trae del Worker de Cloudflare (`GET /estado`, base D1) al empezar y se guarda ahí (`PUT /estado`) al final de cada corrida.

## Ensayo (idea de Marcelo, 29/10/2026) — NO SIRVE

> Probado el 29/10: el sistema rechaza editar guías por la API con HTTP 403 *"La edición de guías está
> deshabilitada por definición de negocio."* La primera prueba creó una guía real con el movimiento
> diferido (6ae3bd2b4550e53821296dee, Torres, TR21–BA15 → Tunuyán, 19:39) y la segunda no pudo editarla.
> `ENSAYO` queda en `0`. El código queda por si el sistema vuelve a permitirlo; las pruebas reales son
> guías reales de viajes reales.

Para probar contra el sistema real sin dejar una guía por prueba: con `ENSAYO=1` la primera prueba crea
una guía con el movimiento diferido (`ENSAYO_DIFERIDO_MIN`, 60 por defecto) y las siguientes la editan
con `PUT /guia/<id>`, corriendo otra vez el horario. La web permite editar mientras
`ahora - movimiento <= 5 h` (`editable()` del listado). El id queda en `estado.guia_ensayo`.
Al terminar se vuelve a `ENSAYO=0`; la guía de ensayo queda con los datos de la última prueba.

## Flota y propios (planilla de Marcelo, 29/10/2026)

- Cada tractor tiene su conjunto actual (`batea`) y su chofer (`chofer`, DNI). Si el pedido no trae
  tractor, se usa el del chofer; si tiene dos (Torres: TR18 y TR14) se le pregunta. Si trae tractor sin
  batea, la batea sale del conjunto.
- VL11 (OJV377, 2 ejes): 7 / 7 / 14 tn (la planilla del 29/10 lo tuvo un rato en 7 / 8 / 15).
- Propio o terceros da igual: sin "Mis Camiones" la guía va como `contratado` con las patentes a mano.
- Los propios se actualizan por Telegram (`/conjunto`, `/batea`, `/baja`, `/tractor`, `/chofer`): quedan en
  `estado.flota_cambios` y se aplican sobre la flota base con `aplicar_cambios`. Desde el 05/11
  `/tractor` acepta batea y chofer en el mismo mensaje (el cambio `tractor` lleva `ba` y `dni`) y cada
  comando contesta una línea con lo que quedó.

## Menú de comandos y /mejora (05/11/2026)

- El menú de Telegram se carga con `setMyCommands` desde el bot (`Bot.cargar_menu`, al arrancar cada
  corrida), solo si cambió: guarda un hash en `estado.menu_hash`. Dos menús: `default` (choferes y
  canteras) y `chat` del admin (todos los comandos). Si Telegram falla, se reintenta la corrida siguiente.
- `/mejora <texto>` (pedido de Marcelo: que choferes y canteras puedan pedir cambios): solo para gente
  dada de alta. Avisa al admin y crea un issue con etiqueta `mejora` usando el `GITHUB_TOKEN` del
  workflow (`permissions: issues: write`, `GH_TOKEN` y `GITHUB_REPOSITORY` en "Procesar Telegram";
  cliente en `bot/github.py`). Si la etiqueta da 422 se crea sin etiqueta; si GitHub falla, el aviso al
  admin sale igual. El cuerpo lleva texto, quién (nombre y usuario de Telegram, sin DNI) y fecha.

## Despertador en Cloudflare (30/10/2026)

El cron de GitHub Actions no es confiable: el 29/10, de ~16 corridas programadas hubo 1 (con 1,5 h de
atraso) y el 30/10 ninguna hasta las 9. Un Worker de Cloudflare con cron cada minuto llama a
`getUpdates` **sin offset** (no confirma nada) y, si hay mensajes y no hay una corrida activa del
workflow `bot`, la arranca con `workflow_dispatch`. Latencia: 1–2 min. Solo arranca corridas cuando
hay mensajes, para cuidar los 2000 min/mes gratis del repo privado. El cron de GitHub queda cada hora
como respaldo. Se descartó el webhook de Telegram porque deshabilita `getUpdates` y obligaba a guardar
los mensajes en Cloudflare.

