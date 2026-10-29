# Diseño: bot de guías de transporte minero (Hormiserv)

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
- **Destino**: se toma de la última guía a ese destino. Si nunca se emitió una guía a ese
  destino, el bot no inventa: consulta a Marcelo.

## Flujo

1. Chofer nuevo: `/alta <DNI>`. Si el DNI está en `datos/flota.json`, Marcelo lo aprueba con un botón.
2. Pedido ("guía a San Martín", "de ripiera a godoy cruz TR21 BA15").
   - "de fretes": no se emite (la guía la hace Frettes). Se confirma el conjunto igual que siempre
     y el bot le pide la guía a Frettes con la línea `TRACTOR - BATEA - EJES - CHOFER - DNI - DESTINO`:
     por Telegram si Frettes tiene `telegram_id` en `flota.json` (lo que Frettes responda sobre ese
     mensaje, link o PDF, se le reenvía al chofer), y si no, con un link `wa.me` de WhatsApp con el
     mensaje ya escrito para que el chofer lo mande con un toque. Sin contacto cargado, avisa a Marcelo.
     El bot no puede mandar WhatsApp solo: haría falta la API de WhatsApp Business (Meta).
   - Con TR y BA explícitos: se emite.
   - Sin conjunto: se le propone al chofer el habitual (botones Sí / Otro) o se le pregunta.
3. Antes de guardar se valida: ejes ↔ tara/neto/bruto, batea dada de baja, patentes, DNI,
   fecha y hora de hoy, tope diario y que no haya una guía del mismo tractor en los últimos 30 min.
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
En Actions se guarda en la rama `estado` al final de cada corrida.
