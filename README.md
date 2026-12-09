# guias-minero-bot

Bot de Telegram de Luis Marcelo Escudero (dueño) que emite las guías de transporte de minerales de sus
clientes (hoy, HORMISERV SRL) en
[transporteminero.mendoza.gov.ar](https://transporteminero.mendoza.gov.ar/concesionario).
Los choferes piden la guía (en privado o en el grupo), el bot confirma el tractor y la batea, la emite copiando
la última guía del tractor (con todos los datos del viaje corregidos) y responde con el link.
Si el retiro es en una cantera de terceros (Frettes u otra), el bot le pide la guía a esa cantera
y le reenvía al chofer lo que conteste.

Diseño completo: [docs/diseno.md](docs/diseno.md) · Mapa del código: [docs/mapa.md](docs/mapa.md)

## Dónde corre

En **GitHub Actions** (la nube de GitHub): no depende de ninguna PC prendida. Lo arranca el
**despertador de Cloudflare** (`cloudflare/`): mira cada 15 segundos (4 veces por minuto) si hay mensajes
nuevos en Telegram y, si hay y el bot no está corriendo, arranca el workflow `bot`. La primera respuesta
tarda unos 30 a 45 segundos (lo que tarda GitHub en arrancar). Después de contestar, la corrida **sigue
escuchando** 75 segundos más (hasta 200 en total): el "Sí, es así" del chofer o su respuesta se atienden
al instante, sin otra espera. GitHub lo corre además una vez por hora como respaldo (su cron solo no es
confiable). Mientras el bot corre, el despertador no mira Telegram (le cortaría la escucha con un HTTP 409). El estado (choferes,
canteras, grupos, pedidos) se guarda en la base D1 del Worker de Cloudflare (`GET/PUT /estado`), no en el repo: el repo es público para que GitHub Actions sea gratis y el estado tiene DNI y nombres. `arrancar-pc.ps1` queda como alternativa.

### Aviso al instante (webhook)

Antes, el chofer tocaba un botón y durante 30 a 90 segundos no pasaba nada visible: tocaba una y otra vez.
Ahora Telegram le manda cada mensaje **al instante** al Worker de Cloudflare (webhook), que:

- si es un **botón**: muestra el cartelito *"⏳ Recibido. Lo estoy procesando, aguardá unos segundos…"* y
  cambia los botones por uno solo, **"⏳ En proceso… aguardá"** (tocarlo solo repite que aguarde). Lo hace
  solo en privado o si el mensaje del bot responde a quien tocó; en un grupo, el botón de otro no se toca.
  Si después el bot no resuelve ese botón (no era para esa persona, el pedido ya no existe), le devuelve
  los botones originales;
- si es un **mensaje en privado**: muestra *"escribiendo…"*;
- lo guarda en una **cola** (base D1 `guias-cola`) y arranca el bot en el momento, sin esperar la vuelta
  de 15 segundos. El bot lee la cola (`GET /cola?offset=N`, igual que `getUpdates`) si tiene los secretos
  `COLA_URL` y `COLA_CLAVE`; sin ellos lee Telegram directo, como antes.

**Volver atrás** (si el Worker falla): `POST /webhook?poner=0` con `Authorization: Bearer <COLA_CLAVE>`
(saca el webhook; los mensajes que esperaban no se pierden) y borrar el secreto `COLA_URL` en GitHub
(*Settings → Secrets and variables → Actions*). **Volver a poner:** `POST /webhook` con la misma clave.

### Instalar el despertador (una vez)

1. Cuenta gratis en Cloudflare: <https://dash.cloudflare.com/sign-up>.
2. Token de GitHub solo para este repo: <https://github.com/settings/personal-access-tokens/new> →
   *Repository access*: **Only select repositories** → `guias-minero-bot` → *Permissions* →
   **Actions: Read and write** → Generate. Copialo (se ve una sola vez).
3. En una terminal, dentro de `cloudflare/`:
   ```
   npx wrangler@4.150.0 login
   npx wrangler@4.150.0 deploy
   npx wrangler@4.150.0 secret put TELEGRAM_TOKEN
   npx wrangler@4.150.0 secret put GITHUB_TOKEN
   ```
   `secret put` pide el valor sin mostrarlo (el token de BotFather y el de GitHub del paso 2).
   Para el aviso al instante, además: `npx wrangler d1 create guias-cola` (el id va en `wrangler.toml`),
   `npx wrangler d1 execute guias-cola --remote --file cola.sql`, una clave al azar como secreto
   `COLA_CLAVE` (cargala con `wrangler secret bulk` desde un JSON: por tubería PowerShell le agrega un
   salto de línea y después no coincide) y en GitHub los secretos `COLA_URL` (la URL del Worker) y
   `COLA_CLAVE`. Por último `POST /webhook` con `Authorization: Bearer <COLA_CLAVE>`.
4. Abrí `https://guias-minero-despertador.<tu-subdominio>.workers.dev/`: muestra qué haría ahora
   (`nada`, `arrancado`, `esperar` o `error` con el motivo).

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
   - `/alta <CUIT> <razón social>` (ej. el CUIT de Frettes y `FRETTES S.A.`) → hacés de esa cantera;
     después `guía de Frettes a Tunuyán TR14 BA09`,
     respondé sobre el pedido que te llega con un link cualquiera y mirá cómo vuelve al "chofer".
6. **Pasar a emitir**: con las guías de prueba bien, Settings → Variables → `EMITIR` = `1`.
   - **Ensayo** (`ENSAYO` = `1`) **no funciona**: el sistema no deja editar guías (HTTP 403). Dejarlo en `0`.
     Lo que hacía: la primera prueba crea **una** guía con el
     movimiento diferido `ENSAYO_DIFERIDO_MIN` minutos (60 por defecto) y las siguientes **editan esa
     misma guía** (la web deja editar hasta 5 h después del movimiento).
     Al terminar: `ENSAYO` = `0`.

## Perfil del bot en Telegram

En `@BotFather` → `/mybots` → el bot → **Edit Bot** (o los comandos sueltos):

| Qué | Comando | Valor |
|---|---|---|
| Nombre visible | `/setname` | `Guías Hormiserv` |
| Foto | `/setuserpic` | `docs/marca/avatar-bot.png` |
| Descripción (la ven antes de tocar Iniciar) | `/setdescription` | Pedí acá tu guía de transporte de áridos de Hormiserv. Primero /alta con tu DNI o CUIL (canteras: CUIT y razón social). Después: guía a San Martín TR21 BA15 |
| "Acerca de" (perfil) | `/setabouttext` | Guías de transporte minero de Hormiserv SRL. |
| Comandos | (solo) | **No hace falta `/setcommands`**: el bot carga el menú solo (`setMyCommands`) en la primera corrida y cada vez que cambia. Todos ven `start`, `alta`, `id` y `mejora`; vos, en tu chat, además los de admin. |

Foto del grupo de choferes: `docs/marca/foto-grupo.png`. Las dos se regeneran con
`python docs/marca/dibujar_perfil.py docs/marca/avatar-bot.png docs/marca/foto-grupo.png`.

El **usuario** (`@...`) de un bot no distingue mayúsculas: `@mescudero_bot` y `@MESCUDERO_BOT` son el
mismo y los dos funcionan en búsquedas y links (`t.me/mescudero_bot`). BotFather no ofrece cambiarlo:
para otro usuario hay que crear un bot nuevo (`/newbot`) y cargar su token en `TELEGRAM_TOKEN`; las
altas de choferes y canteras se conservan (están en el estado, en Cloudflare), pero cada uno tiene que tocar
Iniciar en el bot nuevo.

## Sumar gente

- **Choferes**: abren el bot, `/alta` con su DNI o CUIL, vos aprobás con un botón. El DNI tiene que
  estar en `datos/flota.json` (o cargado con `/chofer`).
- **`/chofer` (o `/choferes`) también da el alta** (11/11): `/choferes 15234658 Pepe Honguito` agrega al
  chofer y lo deja aprobado. Si ya había mandado `/alta` con ese DNI, queda adentro en el momento y le
  llega "ya podés pedir guías"; si todavía no, su **primer** `/alta` con ese DNI entra sin pedirte
  aprobación (una sola vez: otra cuenta con el mismo DNI vuelve a pedirla). `/choferes`, `/tractores` y
  `/bateas` solos dan la lista; con datos, son lo mismo que `/chofer`, `/tractor` y `/batea`.
- **Carga rápida** (11/11, solo vos o un ayudante con ese permiso):
  - **Listas**: `/Equipo/Choferes`, `/Flota/Tractores` o `/Flota/Bateas` (también `/flota choferes`, `/choferes`…)
    con **una línea por cada uno** debajo: `14256389 PEPE HONGUITO` (o el nombre primero), `TR32 AF878MF 3`,
    `BA20 AE933RF 3` (el último número son los ejes: no se adivinan). Carga las líneas que entiende y dice
    cuáles no. Los choferes quedan **con el alta aprobada**: el bot avisa que están en condiciones de pedir
    guías y alcanza con que manden `/alta` y su DNI. `/deshacer` borra la lista entera. Solos, sin líneas,
    dan el listado: tractores con interno + dominio, choferes con **DNI + NOMBRE Y APELLIDO** (y si les
    falta el `/alta`).
  - **Chofer nuevo en tu pedido**: `guia a San Martin, Pepe Honguito 14256389 TR32 BA20`. Si ese DNI no está
    en la flota, el bot carga al chofer con las palabras pegadas al DNI, le aprueba el alta y sigue con la
    guía. Solo en tus pedidos. Tractores o bateas nuevos no se cargan así: les faltan la patente y los ejes.
  - **Destino nuevo**: `/direcciones Obra Maipú; Ruta 60 Km 5, Maipú` (nombre; dirección, departamento). Con
    el mismo nombre, la corrige. La primera guía a un lugar nuevo te la consulta para hacerla a mano,
    porque el bot copia los datos de la última guía a ese lugar.
  - **Cantera**: `/cantera 30-12345678-9 FRETTES HNOS S.A.` (o la razón social primero y "cuit" con el
    número). Valida el CUIT, los choferes ya la pueden nombrar y, cuando la cantera mande su `/alta` con ese
    CUIT, entra sin que la apruebes. Para probar vos como cantera sigue siendo `/alta CUIT RAZÓN SOCIAL`.
- **Invitaciones** (11/11). Telegram no deja que un bot le escriba primero a nadie (ni por número de
  teléfono), así que el chofer da el primer paso con un toque:
  - **Link personal**: cada `/chofer` o lista de choferes trae un botón por chofer, «📨 Mandarle el link a…»,
    que abre Telegram para elegirle el contacto, con el mensaje ya escrito ("Ya podés pedirnos guías a
    HORMISERV SRL por Telegram…"). El chofer toca el link, aprieta «Iniciar» y queda dado de alta sin
    escribir nada. El link **no vence**, pero sirve **una sola vez** y es un código al azar (no el DNI).
    `/invitar Honguito` (o el DNI) lo **renueva**: el anterior deja de andar.
  - **Y su QR** (11/11): apenas se carga cada chofer, el bot te manda además la imagen del **QR de su link
    personal**, para mostrárselo en la pantalla o imprimirlo. Mismo link: sirve una vez y `/invitar` lo
    renueva. La confirmación ya no menciona el `/alta` (sigue andando igual, pero el camino es link o QR).
    La imagen la arma api.qrserver.com, que ve ese link: por eso es de un solo uso.
  - **Bienvenida**: al quedar adentro (por link, `/alta` o aprobación) el chofer recibe "✅ Hola Pepe, ya
    podés pedirnos guías a HORMISERV SRL", más "como chofer de …" si es de otra empresa.
  - **Choferes de otras empresas**: `/Equipo/Choferes TRANSPORTES PEREZ` con la lista abajo (o la empresa
    sola en la primera línea). `/flota choferes` los separa por empresa.
  - **QR para imprimir**: `/qr` manda la imagen del QR del bot (`t.me/<bot>?start=alta`). **No vence ni hay
    que renovarlo**: es el link al bot, sin datos de nadie. Al escanearlo se abre el bot con la ayuda del
    `/alta`. La imagen la arma api.qrserver.com, que solo ve ese link público.
  - **Aviso en el grupo**: si el bot está en un grupo, la lista trae «📢 Avisar en el grupo», que saluda a los
    nuevos ahí (una sola vez por lista).
  - **Recordatorio**: el resumen de las 19 suma los choferes y canteras cargados hace más de 2 días que todavía
    no entraron, con el `/invitar` de cada uno.
  - `/invitar` y `/qr` van con el permiso `chofer` de los ayudantes.
- **Ayudantes** (11/11): `/permiso <quién> <qué>` les da a otras personas algunos comandos tuyos.
  *Quién*: un chofer ya dado de alta (por nombre o DNI) o el ID de Telegram de cualquiera (lo ve
  mandándole `/id` al bot; Telegram no le muestra al bot los números de teléfono). *Qué*: `todo`,
  `nada` (se los saca) o algunos de `alta` (le llegan los pedidos de alta con los botones para aprobar),
  `chofer`, `tractor`, `batea`, `baja`, `conjunto`, `flota`, `deshacer`, `parejas`, `estado`, `pausa`
  (y `/seguir`), `pdf`, `prueba`, `direcciones` (cargar destinos) y `cantera` (cargar canteras). Ej: `/permiso Torres chofer tractor batea alta`,
  `/permiso 123456789 todo`. `/permisos` da la lista. `todo` es todo menos dar permisos, que queda solo
  para vos. El ayudante recibe un aviso y su menú muestra solo lo suyo; cada cambio de flota que carga te
  llega a vos ("👷 Torres cargó: …", con `/deshacer` si está mal) y en cada alta que aprueba se ve quién fue.
- **Grupo**: creá el grupo, agregá al bot y escribí `/grupo` ahí (solo vale si lo mandás vos). En el
  grupo el bot solo toma los mensajes que dicen "guía" (o una cantera) y no contesta el resto de la
  charla. El `/alta` se manda por privado.
- **Frettes y otras canteras o ripieras**: abren el bot y mandan `/alta` con su CUIT y razón social,
  ej. `/alta 30-12345678-9 ARIDOS EJEMPLO S.A.`. El bot valida el CUIT y vos aprobás. Desde ahí les
  llegan los pedidos (con el CUIT de Hormiserv) y lo que respondan sobre cada uno (link, PDF o foto)
  se le pasa al chofer. Los choferes la nombran por su razón social ("guía de Ejemplo a Tunuyán");
  si la llaman distinto, sumá el alias en `datos/flota.json` → `canteras` y recargá `FLOTA_JSON`.
- **Qué conjuntos registrar como propios** (`/parejas`, o `/parejas 6 meses`): el bot cuenta los viajes
  de cada tractor+batea de los últimos meses y propone la lista a cargar en Mis Camiones, uno por tractor
  y por batea (la web no deja repetir una batea), dice qué porcentaje de los viajes cubren, cuáles ya
  están registrados y cuáles faltan. Lo que no pase por un conjunto registrado sale como **terceros**,
  con las patentes a mano, y funciona igual.
- **Tractores y bateas sueltos** (05/11): la web de minería no deja repetir una batea con otro tractor,
  así que el bot **no guarda parejas fijas**. La batea se dice en cada pedido (`guía a Godoy Cruz TR32 BA24`);
  si falta, el bot la pregunta y recuerda la última usada con ese tractor. Cada tractor sí tiene su chofer
  habitual. Con "propio" el sistema toma la batea registrada con el tractor en Mis Camiones: si la del
  pedido es otra, la guía sale como **terceros** (contratado) con las patentes a mano.
- **Conjuntos probables, no fijos** (11/11): quién maneja qué tractor y con qué batea cambia seguido, así
  que lo que el bot propone sale del **historial de guías emitidas** (los últimos 60 días que guarda):
  si el chofer pide sin decir tractor ni batea ("guía a Tunuyán"), le propone el conjunto de **su último
  viaje** y se lo hace confirmar ("🔁 Es el conjunto de su último viaje: si cambió, tocá «Otro
  conjunto»"); nunca sale sin confirmar. El chofer de un tractor es el que lo manejó último (para el
  aviso "suele ir con", para saber si un pedido completo sale directo y en `/flota tractores`). Lo cargado
  con `/conjunto` o `/tractor ... Torres` queda solo de respaldo, para cuando todavía no hay viajes.
- **Propios** (vos, por privado): `/flota` da los números y `/flota tractores`, `/flota bateas`,
  `/flota choferes` o `/flota todo` el listado (partido, porque entero no entra cómodo en un mensaje);
  `/deshacer` borra el último cambio de flota y dice qué deshizo (o cancela un `/batea` que quedó
  esperando los ejes); `/chofer 30123456 JUAN PEREZ`
  agrega o corrige un chofer (si un `/alta` falla, el bot te avisa con el DNI que escribió); `/conjunto TR18 Torres`
  cambia el chofer habitual de un tractor; `/batea BA23 AB123CD` agrega una batea; `/baja BA14`
  (o la patente) da de baja una batea vendida; `/tractor TR40 AB123CD 3` agrega un tractor (3 = sus ejes) y
  `/tractor TR40 AB123CD 3 Torres` lo agrega con su chofer (si el chofer no
  está en la lista, no guarda nada). Cada comando contesta **una línea** con lo que quedó (ej. `✅ Tractor
  agregado: TR40 (AB123CD) · 3 ejes (+3 de la batea = 6) · Torres`). Se guardan en el estado del bot, encima
  de `datos/flota.json`. No tocan Mis Camiones del sistema.
- **Pedir cambios al bot** (cualquiera dado de alta: chofer, cantera o vos): `/mejora` y el texto, ej.
  `/mejora que me avise cuando sale la guía`. Te llega a vos por Telegram (quién lo pidió y qué) y queda
  anotado como **issue** en GitHub con la etiqueta `mejora` (título = primeras palabras). Al que lo pidió
  le contesta "Recibido, se lo pasé a Marcelo". Si GitHub falla, el aviso te llega igual.
- **Menú de comandos**: el botón «Menú» de Telegram lo carga el bot solo. Choferes y canteras ven
  `/start`, `/alta`, `/id`, `/mejora` y `/direcciones`; vos ves además `/estado`, `/flota`, `/chofer`, `/tractor`,
  `/batea`, `/conjunto`, `/baja`, `/deshacer`, `/parejas`, `/pausa`, `/seguir`, `/prueba`, `/pdf`,
  `/permiso` y `/permisos`; cada ayudante, lo que le diste.
- Vos (admin): `/estado`, `/pausa`, `/seguir`, botones Emitir / Cancelar en las consultas, y:
  - `/prueba`: revisa sitio, login, guías, Mis Camiones y límites, y cómo sale cada tractor (propio
    con su batea, propio con la batea a mano, o terceros). No crea nada.
  - `/prueba guía a Tunuyán TR32 Martinez`: **prueba real, sin confirmaciones**. Emite la guía de verdad
    al instante (aunque `EMITIR` esté en 0, sin control de duplicados) y te llega el
    resumen, el link y el **PDF**. Solo la frenan las validaciones (pesos, departamento, conductor).
- Toda guía emitida llega con el resumen, el link y el PDF adjunto (`guia-<ID>.pdf`), al que la pidió y
  también a vos en la copia (el bot te copia el mismo PDF que recibió el chofer). Si el PDF no
  sale (el sistema tarda en generarlo: se reintenta 3 veces cada 5 s; o Telegram lo rechaza), el motivo
  queda en el log de Actions y te llega un aviso con el link. `/pdf` solo te reenvía los PDF que no te llegaron: los de hoy sin marca y los de cualquier día cuyo envío quedó anotado como fallido (las de antes de anotar entregas no, no se sabe si llegaron);
  `/pdf <ID o link>` (o los últimos 6 caracteres del ID, como los muestra `/auditoria`: `/pdf 7371aa`) te reenvía el PDF de
  cualquier guía ya emitida. Para probarlo sin Telegram: Actions → bot → Run workflow → campo `pdf` con
  el ID de la guía (corre `python -m bot --pdf <ID>` y te lo manda a vos).
- **`/auditoria`** (09/12/2026) cuenta las guías de un período y dice qué entrega falló. `/auditoria` = 7
  días, `/auditoria 30`, `/auditoria hoy`, `/auditoria 27/11` (tope: 60 días, lo que guarda el bot). Dice:
  pedidos al bot (con guía, sin guía por motivo, abiertos: suman el total); la **página de Minería** (total,
  del bot y cargadas a mano en la web; marca una guía del bot que no aparezca allá); y la entrega de cada
  guía del bot: aviso al chofer, PDF al chofer, tu copia del PDF y aviso a la app de equipos (ok / falló /
  sin dato). Cada guía anota eso al emitirse (`chofer_avisado`, `pdf_chofer`, `pdf_admin`, `aviso_app`
  en el pedido); lo de antes del 09/12 sale "sin dato". Si hay avisos a la app que fallaron o sin dato, te
  ofrece **📤 Reenviar N avisos a la app**: la app ignora las guías que ya tiene, así que no se duplica
  nada. Lo podés dar a un ayudante con `/permiso <quién> auditoria`; el reenvío es solo tuyo.
  La columna de la app cuenta solo desde el **27/11** (`APP_DESDE`): antes el aviso no existía, así que
  esas guías no son avisos perdidos y no se reenvían. El reenvío va **por tandas de ~90 s**
  (`TIEMPO_REENVIO`), porque la corrida de GitHub se corta a los 5 min. Si quedan, te ofrece
  "📤 Seguir: N más".

## Avisos: nadie se queda esperando

- **Al chofer, si su guía se traba.** Antes, cuando el sistema de minería no respondía o la corrida se
  cortaba mientras se guardaba, el aviso te llegaba solo a vos y el chofer seguía esperando en la cantera.
  Ahora también se le avisa a él, siempre con la verdad (nunca "Marcelo lo está viendo" si nadie lo está
  viendo: *"Ya le avisé a Marcelo"*), *"Tu guía quedó a medias… no la pidas de nuevo todavía"* y, si un pedido queda sin terminar de un día
  para el otro, *"lo cerré, pedila de nuevo"*. Si el aviso no sale, no frena nada: queda en el log.
- **Resumen del día**, de las 19 en adelante, una sola vez: guías emitidas (con chofer, destino y hora),
  las que quedaron sin salir con el motivo, las que esperan respuesta y si la emisión está en pausa. Los
  días sin movimiento no manda nada.
- **Cierre del día anterior**, en el mismo mensaje. A veces terminan más tarde que las 19 y esas guías no
  entraban en ningún resumen. El cierre sale solo si ese día vale la pena volver a contarlo: entró algo
  **después** de las 19 (no lo vio nadie) o quedó algo sin cerrar. Si ayer terminó tranquilo y temprano,
  no se repite.
- **Si un mensaje esperó mucho.** El despertador arranca el bot a los segundos de llegar un mensaje. Si un
  mensaje esperó 10 minutos o más en horario de trabajo (lunes a sábado, 7 a 20), te avisa (una vez por
  hora como mucho): el despertador falló y lo agarró el cron de respaldo de GitHub. Antes se medía el
  hueco entre dos corridas, y eso daba **falsa alarma** ("Estuve 113 minutos sin correr", 01/12): sin
  pedidos el bot no corre, y está bien.
- **Página de Minería caída** (`transporteminero.mendoza.gov.ar` responde 5xx, no contesta o tarda
  demasiado). No es culpa del pedido ni del bot. Cada consulta se reintenta 2 veces en la misma corrida
  (a los 3 y 8 segundos); crear la guía **nunca** se reintenta (podría duplicarse). Si sigue caída, el
  pedido queda en `reintentar`: el chofer recibe *"La página de Minería no anda… te mando la guía apenas
  salga. No hace falta que la pidas de nuevo"*, a vos te llega un solo aviso (con 🔁 Probar ahora y ❌
  Cancelar) y el error se muestra legible (el título de la página, no el HTML). El workflow marca el paso
  "Quedan guias para reintentar" y el despertador vuelve a arrancar el bot cada ~3 minutos. Cuando sale,
  te avisa "🟢 La página de Minería volvió (estuvo caída N min)". A las 3 horas (o al otro día) deja de
  intentar y se lo dice a los dos. Otros errores (clave mal, 401) no se reintentan: van a vos.
- **Corte de red con Telegram** (`Connection reset by peer`, timeout). Cada llamada a Telegram se
  reintenta 2 veces (a los 2 y 4 segundos). Antes no: el 09/12 la guía salió en Minería, pero el
  "✅ Guía emitida" al chofer cortó y se perdieron el aviso, el PDF y tu copia (te llegó solo
  *"⚠️ Error interno procesando un mensaje: URLError…"*). Si el corte fue justo después de que Telegram
  lo recibió, el mensaje puede llegar repetido: es preferible a perderlo. Un error HTTP de Telegram
  (por ejemplo 400) no se reintenta.
- **Aviso a la app de equipos con 403** (`HTTP Error 403: Forbidden`, cuerpo `error code: 1010`). No es la
  clave (una clave mal da 401): es Cloudflare, que corta a quien se presenta como `Python-urllib`. El aviso
  manda `User-Agent: guias-minero-bot` desde el 09/12. Toda llamada nueva a un Worker de Cloudflare tiene
  que llevar User-Agent propio.

## Cambiar el origen y el destino desde el chat

Al confirmar el pedido, el bot ofrece **📍 Otro origen** y **📍 Otro destino**. Tocando uno aparecen las
direcciones ya cargadas en `lugares` de `datos/flota.json` y se elige con un toque: no hay que escribirlas.

| Lugar | Dirección | |
|---|---|---|
| Ripiera Luján (HORMISERV SRL) | RN7 Km 1072, Luján de Cuyo, Mendoza | **origen predeterminado** de todos los tractores |
| Planta Principal (Godoy Cruz) | Primitivo de la Reta 540, Godoy Cruz, Mendoza | |
| Planta San Martín | RN7 Lateral Sur Km 1002, San Martín, Mendoza | |
| Planta Tunuyán | RN40 Km 78, Tunuyán, Mendoza | |
| Planta Luján | RN7 Km 1072, Luján de Cuyo, Mendoza | misma dirección que la ripiera |

**Cómo nombrarlos al escribir.** Cada lugar entiende varias formas: `planta principal` o `la planta`
(Godoy Cruz), `planta san martín`, `planta tunuyán`, `planta luján`, `la ripiera` o `luján de cuyo`.
Gana siempre **el nombre más largo**: `planta luján` no cae en la ripiera ni en la planta principal,
aunque `luján` y `planta` sean pedazos de ese mismo texto.

**Links de Google Maps.** Cada lugar tiene su `direccion` escrita y el bot arma el link al mapa solo. Va
en tres lugares: al confirmar el pedido (el mapa del destino), en la guía emitida (origen y destino) y en
**`/direcciones`**, que la puede pedir cualquiera —al chofer le sirve para ir—. Si querés el punto exacto
y no una búsqueda, pegá el link en el campo `maps` del lugar y el bot usa ese.

Fuera de Mendoza no se hacen viajes de áridos (Marcelo, 06/11), así que San Juan (Chimbas) salió de
la lista. Si alguna vez vuelve, se agrega de nuevo en `lugares` con su `direccion` y listo.

**Ojo con Planta Luján**: comparte dirección con la ripiera, así que una guía entre las dos no es un viaje.
El bot ahora compara la **dirección** y no la clave, así que ese pedido lo manda a mano en vez de emitirlo. El lugar que ya está del otro lado
del viaje no se ofrece, para que el origen y el destino nunca sean el mismo. Al elegir, el bot vuelve a
mostrar el viaje para confirmarlo.

Los mismos botones salen cuando el bot pregunta **¿a qué destino va?**, y el destino se puede seguir
escribiendo a mano como antes. Con una cantera de terceros el origen es la cantera: ahí no se cambia.

## Videos tutoriales

Dos videos verticales con el mismo dibujo que el flyer «Guía Fácil Hormiserv» y voz en off argentina
(datos inventados). El camión copia el de verdad —Mercedes-Benz Axor con batea Randon, ver abajo— y
**la cantidad de ejes se respeta en cada escena**: el tractor lleva uno adelante y el resto atrás, y la
batea los lleva todos atrás. La ficha de un tractor dibuja solo el tractor; la de una batea, solo la batea:

- `tutorial-choferes.mp4`: entrar tocando el link que manda Marcelo (o escaneando el QR) y «Iniciar», la
  fórmula, pedir la guía, confirmar el camión de su último viaje cuando no lo dice, cambiar el destino con
  los botones y `/mejora`. Para el grupo de choferes.
- `tutorial-marcelo.mp4`: el menú, `/chofer` con el botón «Mandarle el link» y el QR personal, la carga rápida
  (`/Equipo/Choferes`, `/Flota/Tractores`, `/Flota/Bateas`) y sus listas, el chofer nuevo dentro de un
  pedido, los conjuntos probables (`/conjunto` de respaldo), `/baja`, `/direcciones` y `/cantera`,
  ayudantes con `/permiso` y `/permisos`, `/qr` e `/invitar`, `/pdf` y mejoras.

Los textos de los mensajes son los reales de `bot/flujo.py` (copiados en `hacer_videos.py`): si cambian
allá, hay que cambiarlos en el guion. El QR que se ve es de verdad (`t.me/mescudero_bot?start=alta`, el
mismo de `/qr`) y se puede escanear desde el video.

Se regeneran cuando cambia el bot (el guion está en `CHOFERES` y `MARCELO`):

```
pip install playwright edge-tts qrcode
python -m playwright install chromium
python docs/tutorial/hacer_videos.py ../tutorial            # los dos
python docs/tutorial/hacer_videos.py ../tutorial choferes   # uno solo
```

`docs/tutorial/escenario.html` es el dibujo (copia del flyer); el script lo filma cuadro por cuadro.
El camión está redibujado (11/11) a partir de las fotos del TR21 y la BA15 que pasó Marcelo: el
tractor es un Mercedes-Benz Axor 2541 de cabina alta (franja oscura del techo, ventanilla, panel de
la litera, franjas grises en la puerta, parte baja gris con el pasarruedas, estribos, espejo y
tanque de combustible) y la batea una Randon volcadora de caja redondeada con costillas, baranda,
frente inclinado con el pistón y la escalera, chasis oscuro, guardabarros gris y patas de apoyo.
Sigue la idea del flyer: tractor blanco con contorno negro, batea gris e internos en negro. Se probó
generar el camión con IA (Cloudflare Workers AI, FLUX): sale lindo pero de tres cuartos, con otra
batea y otros ejes, así que quedó solo como guía de estilo y el dibujo sigue siendo SVG a mano.
La cantidad de ejes del tractor y de la batea se respeta en cada escena.
Necesita `ffmpeg` e internet (letras de Google Fonts y la voz `es-AR-TomasNeural`). Los MP4 no se suben al repo.
El render va en dos tiempos: primero los cuadros a disco con el navegador, y recién después ffmpeg
con el navegador ya cerrado. Con los dos abiertos a la vez una máquina de 8 GB se queda sin memoria
y x264 se cae a mitad del video.

## Ejes y pesos

El bot **suma los ejes** en cada guía: ejes del tractor + ejes de la batea del pedido. El total define la
tara, el neto y el bruto. Pesos correctos para minería (Marcelo 05/11); todas las bateas son D3 (3 ejes juntos).

| Tractores | Ejes del tractor | + batea | Total | Bruto |
|---|---|---|---|---|
| TR14, TR18, TR20, TR35 | 2 | 3 | 5 | 42 t (17 + 25) |
| TR21, TR23, TR32, TR34 | 3 | 3 | 6 | 45 t (18 + 27) |
| VL11 (sin batea) | 2 | — | 2 | 14 t (7 + 7) |

- En `datos/flota.json`, `ejes` y `batea` de cada tractor son el total con su batea de antes: el bot resta
  los de esa batea para saber los del tractor (o usa `ejes_tractor` si está) y después olvida la batea.
  Las bateas guardan sus ejes en `ejes_bateas`.
- **Los ejes nunca se asumen.** Si `/batea` o `/tractor` no los traen, el bot los pregunta con botones
  (2, 3 o 4 para una batea; 2 o 3 para un tractor) y no guarda nada hasta tenerlos: de los ejes salen la
  tara, el neto y el bruto de la guía, así que una batea de 2 cargada como de 3 da mal toda la guía.
  Se contesta tocando el botón o escribiendo el número.
- `/tractor TR40 AB123CD 2` (2 o 3) son los ejes del tractor; con 4 o más (`/tractor TR40 AB123CD 6`) es el
  total con una batea de 3.

## Seguridad

Revisión del 06/11/2026. Lo que está puesto:

- **Secretos**: ninguno en el código. Van en los secretos de GitHub (`TELEGRAM_TOKEN`, `ADMIN_CHAT_ID`,
  `GUIAS_EMAIL`, `GUIAS_PASSWORD`, `FLOTA_JSON`) y en los del Worker. `datos/flota.json`, `.env`,
  `estado/` y `privado/` están en `.gitignore`. Los errores nunca imprimen la clave ni el token.
- **Quién puede qué**: los comandos de la flota, `/pausa`, `/estado`, `/pdf` y los botones de aprobar,
  emitir y de los ejes son **de Marcelo y de los ayudantes a los que él les dio ese permiso** con
  `/permiso` (se compara el ID de Telegram). Dar permisos y los botones Emitir / Cancelar son solo de
  Marcelo. Ojo: un `/chofer` deja el alta de ese DNI aprobada hasta que alguien la use, así que conviene
  cargarlo cuando el chofer ya está por mandar su `/alta`. Los botones de un pedido
  son solo del que lo pidió. En un grupo que Marcelo no autorizó con `/grupo`, el bot ni lee.
- **La URL del Worker es pública**, así que `GET /` solo mira y cuenta: no arranca el bot. Arrancarlo
  queda para el cron de Cloudflare. Si no, cualquiera con la URL podría hacer correr el bot sin parar.
- **Nada de contar quién es chofer**: `/alta` con un DNI que no está en la lista contesta exactamente lo
  mismo que con uno que sí. Si no, probando DNIs se averigua quiénes trabajan en Hormiserv.
- **Topes por persona y por día**: 5 avisos de alta fallida y 10 `/mejora` (que abre un issue en GitHub).
  Las guías no tienen tope diario: cuando sale la número 16 del día, a Marcelo le llega un solo aviso
  (📊) y el resumen diario lo marca. No frena ninguna guía.
- **Entrada**: todo lo que escribe el chofer se lee con expresiones regulares acotadas (internos,
  patentes, DNI, CUIT con dígito verificador). El ID de guía de `/pdf` tiene que ser 24 dígitos hexa.
  No hay base de datos ni HTML: no hay lugar para inyección de SQL ni XSS.
- **Dependencias**: el bot es solo biblioteca estándar de Python. No hay paquetes de terceros que
  actualizar ni vulnerabilidades que seguir.
- **El estado se poda**: los pedidos de más de 60 días se borran en cada arranque (se conserva el último
  emitido de cada tractor). El `estado.json` viaja entero al Worker de Cloudflare (`PUT /estado`) en cada corrida.

## Aviso a la app de equipos (opcional)

Cada guía emitida se avisa con un solo pedido a la app de equipos HSV (`POST {APP_URL}/api/guia`, clave en el encabezado
`X-Clave-Guias`): ahí queda como un viaje y la app cruza (equipo FDS o en taller, batea de baja, conjunto distinto) y avisa
por Telegram. Se activa con dos **secretos del repo**, `APP_URL` y `APP_CLAVE`; sin ellos no hace nada. Es de mejor esfuerzo:
si la app no responde, la guía igual sale y el bot sigue (código en `bot/aviso_app.py`, tests en `tests/test_aviso_app.py`).

## Datos

`datos/flota.json` (empresa, tractores, bateas, choferes con DNI, lugares, canteras) **no se sube a git**.

**El código no nombra a ningún cliente.** La empresa para la que se emiten las guías va como dato en
`flota["empresa"]` (`{"nombre": "...", "cuit": "..."}`): de ahí salen la bienvenida, `/start`, los avisos de
alta y el pedido a canteras. Sin ese dato, el bot dice "la empresa" y no manda CUIT. Un test lo controla.
En el repo está `datos/flota.ejemplo.json` con DNIs inventados, que usan los tests.

## Tests

```bash
python -m unittest discover -s tests -t .
```
