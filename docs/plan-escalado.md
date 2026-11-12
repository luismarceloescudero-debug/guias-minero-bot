# Plan de escalado: de un cliente a app para las canteras de Mendoza

Escrito el 12/11/2026. Es un plan, no algo hecho: nada de esto está construido todavía.

## Quién es quién

- **Marcelo es el dueño** del bot, del código y de la marca.
- **Hormiserv SRL es su cliente principal** (el cliente 1), no el dueño. En el código no figura: su
  nombre y su CUIT son datos de la flota, como serán los de cualquier otra empresa (12/11/2026).

## La idea en una frase

Hoy el bot es un traje a medida para Hormiserv. Para venderlo hay que convertirlo en un local
con muchas cajas: cada cantera tiene su caja, su llave y sus papeles, y ninguna ve la de otra.

## Lo más importante antes de gastar un peso

1. **El permiso del gobierno es el riesgo número uno.** El bot usa la API (la "puerta trasera" en
   JSON) de `transporteminero.mendoza.gov.ar`. No es una API pública ni documentada: la provincia
   la puede cambiar o cerrar sin avisar, y con un cliente se arregla en una tarde, con treinta no.
   Antes de vender, **hay que hablar con la Dirección de Minería** y, si se puede, conseguir el OK por
   escrito (o mejor, un acceso oficial). La Ley 9529, art. 191, ya prevé que la guía la complete el
   productor "o toda persona autorizada": hay que confirmar si eso cubre a un sistema que emite
   por mandato de la cantera.
2. **Guardar las claves de otras empresas es una responsabilidad grande.** Si se filtra la clave de
   una cantera, alguien puede emitir guías a su nombre. Eso pide cifrado serio, un contrato firmado
   (mandato) y un seguro de responsabilidad.
3. **No hay "modo ensayo"** en el sistema: cada prueba es una guía real (ver README). Todo el plan de
   calidad tiene que vivir con eso.

Recomendación: los pasos 1 y 2 de la fase 0 van antes que cualquier línea de código nueva.

---

## Fase 0 · Auditoría previa (2 a 3 semanas)

Revisar la casa antes de invitar gente. Cada punto termina en una lista de arreglos con prioridad.

### 0.1 Legal y normativa (decisión de Marcelo, con abogado)

- **Presentación ante la Dirección de Minería** (Marcelo decidió hacerla, 12/11/2026). Llevar:
  - Una hoja con qué hace el bot y qué gana la Dirección: guías completas y sin errores de tipeo,
    menos camiones sin guía en ruta, mejor trazabilidad.
  - El video de choferes y una demo en vivo con un pedido de verdad.
  - Una ficha de seguridad: dónde se guardan las claves y los datos, quién los ve.
  - Qué pedirles: el aval por escrito, si hay o habrá una API oficial o un usuario "autorizado" por
    empresa (art. 191), **un entorno de prueba** (hoy no existe: toda prueba es una guía real) y un
    canal para enterarse antes de cambios en el sistema.
- Datos personales (Ley 25.326): el bot guarda DNI, nombres e IDs de Telegram de choferes de otras
  empresas. Hace falta política de privacidad, consentimiento del chofer y evaluar la inscripción de
  la base de datos ante la AAIP.
- Forma de facturar: monotributo o una sociedad de Marcelo. Define precios con o sin IVA.
- Modelo de contrato: mandato para emitir guías, límites de responsabilidad, qué pasa si el sistema
  provincial se cae.

### 0.2 Código (lo hace Claude)

Lo que hoy está atado a Hormiserv y habría que soltar:

| Hoy | Problema para escalar |
|---|---|
| Un solo admin (`ADMIN_CHAT_ID`) y una sola cuenta del sistema (`GUIAS_EMAIL`) | Todo es de una empresa |
| `FLOTA_JSON` en un secreto de GitHub | Cada cambio de flota de un cliente pediría tocar secretos |
| Estado en `estado.json` subido con `push -f` a la rama `estado` | Con varios clientes a la vez se pisan; no es una base de datos |
| Corre en GitHub Actions, despertado por Cloudflare | Repo privado = minutos de Actions contados; cada arranque tarda ~20 s |
| Lugares y alias propios de un cliente | Hay que pasarlos a la configuración de cada empresa (el nombre y el CUIT ya son datos desde el 12/11) |

Además: correr `graphify` para el mapa completo, revisar cobertura de tests (hoy 128 + 5 del Worker),
y medir cuántas guías por día emite Hormiserv y cuántas fallan (es la vara para el resto).

### 0.3 Seguridad

- Revisión con las skills `security-review` y `owasp-top-10-testing` sobre el código nuevo.
- Prueba de que una empresa **no puede** ver ni tocar nada de otra (test automático obligatorio).
- Plan de qué hacer si se filtra una clave (rotación, aviso al cliente, aviso a Minería).

### 0.4 Dependencia del sitio provincial

- Guardar ejemplos reales (sin datos personales) de cada respuesta de la API: `/login`, `/guia`,
  `/camion`, `/config/cargas`. Sirven para tests y para detectar cambios.
- Medir cuánto tarda y cuántas veces se cae el sitio por semana.

**Terminado cuando:** hay un informe con semáforo por área y la respuesta de Minería (aunque sea "no
sabemos").

---

## Fase 1 · Investigación de mercado (3 semanas, en paralelo con la fase 0)

### 1.1 Cuántos clientes posibles hay

No encontré un número público de canteras de áridos activas en Mendoza. Cómo conseguirlo:

- Pedir por acceso a la información pública el listado del **Registro de Productores Mineros**
  (ReProM) de tercera categoría: razón social, departamento, si está activo.
- Cruzarlo con Google Maps ("ripiera", "cantera de áridos", "planta de áridos") por zona: Luján,
  Las Heras, Lavalle, Maipú, San Martín, Valle de Uco, San Rafael.
- Sumar a los transportistas: la guía también la completan "personas autorizadas que transporten".
  Un fletero con varios camiones que carga en varias canteras es otro tipo de cliente.

### 1.2 Qué les duele y cuánto pagarían

Entrevistar 8 a 10 canteras (15 minutos, en persona o por teléfono):

- ¿Quién emite hoy las guías y cuánto tiempo le lleva por día?
- ¿Tuvieron camiones parados esperando una guía? ¿Multas en controles de ruta?
- ¿Usan WhatsApp o Telegram con los choferes?
- ¿Pagarían por camión, por guía o un abono fijo?

### 1.3 Competencia

Buscar si algún sistema de gestión de canteras o software de balanza ya emite la guía. Si existe,
la ventaja de este bot es que el chofer lo pide desde el celular sin aprender nada.

Visto el 12/11/2026: **Multabot** (multabot.com.ar) sigue multas de flotas y publica notas sobre la guía
de tránsito de minerales. No emite guías. Puede ser competencia en la parte de multas o un aliado.

**Terminado cuando:** hay una planilla con el listado de canteras, tamaño estimado (camiones),
contacto y prioridad, y un precio tentativo.

---

## Fase 2 · Arquitectura para muchas canteras

### 2.1 Cómo se ve desde afuera

- **Un solo bot de Telegram** para todos (por ejemplo "Guías Mineras Mendoza"). Cada chofer queda
  atado a su empresa al entrar con el link o el QR de su cantera (ya existe: invitaciones de un solo
  uso). Es lo más fácil de mantener.
- Opción premium: **bot con el nombre de la cantera** (su propio token de Telegram) que corre sobre
  el mismo sistema.
- Más adelante, un **panel web** para el dueño de cada cantera: flota, guías del mes, PDF,
  ayudantes, factura. Al principio todo sigue por Telegram, como hoy.

### 2.2 Cómo se ve por dentro

```
Telegram ──webhook──▶ Cloudflare Worker (portero: valida y encola)
                              │
                              ▼
                    Servicio Python (el bot de hoy, adaptado)
                    · siempre prendido, contenedor en Fly.io / Railway
                    · una cola de trabajos por empresa
                              │
              ┌───────────────┼────────────────┐
              ▼               ▼                ▼
        Postgres          Bóveda de        transporteminero
     (una fila por        claves cifradas   .mendoza.gov.ar
      empresa en cada     (llave fuera de   (con freno por
      tabla)              la base)          empresa)
```

Por qué así:

- **Webhook en vez de despertador**: Telegram avisa al instante; no hace falta el cron cada minuto.
- **Postgres** reemplaza a `estado.json`: varias empresas escribiendo a la vez sin pisarse, copias de
  seguridad automáticas y poder volver a cualquier minuto de los últimos días.
- **Cada tabla lleva `empresa_id`** y la base tiene reglas (row level security) que no dejan leer
  filas de otra empresa aunque el código se equivoque.
- **Claves del sistema provincial cifradas**, con la llave en otro lugar (secreto del proveedor). El
  bot las descifra solo en el momento de emitir y nunca las escribe en logs.
- **Cola de pedidos persistente**: si el sitio provincial se cae, el pedido espera y se reintenta;
  no se pierde nada y el chofer recibe aviso (ya existe el aviso de "guía trabada").
- **Freno por empresa** (rate limit): ninguna cantera puede saturar el sitio provincial y hacer que
  bloqueen a todas.
- El código sigue en Python y reutiliza `bot/pedidos.py`, `bot/guia.py` y `bot/sistema.py` casi
  enteros. Lo que cambia es de dónde salen la flota, el estado y las claves.

Costo de infraestructura estimado: 20 a 60 USD por mes para las primeras 30 canteras (servidor,
base de datos, monitoreo en planes chicos). Hay que confirmarlo con precios del día.

### 2.3 Migración sin cortar a Hormiserv

1. Construir lo nuevo al lado, sin tocar el bot actual.
2. Cargar a Hormiserv como "empresa 1" con su flota y su historial.
3. Una semana con los dos andando: el nuevo solo prepara, el viejo emite. Comparar que armen la
   misma guía.
4. Pasar la emisión al nuevo. El viejo queda apagado pero listo para volver en 5 minutos.

---

## Fase 3 · Arreglos de errores 24/7, automáticos

La idea: **el sistema se cuida solo de noche y los fines de semana, y una persona decide solo lo
riesgoso.** Como un edificio con alarma, matafuegos automáticos y un encargado que atiende el
teléfono cuando suena algo grave.

### 3.0 La meta: cero fallos que lleguen al cliente

Marcelo pide que funcione al 100 % y que los errores se corrijan antes de que alguien los note. Dicho
con honestidad:

- **Lo que sí se puede prometer**: ningún pedido se pierde, ningún error nuestro pasa sin que lo
  sepamos primero, y ningún cambio nuevo llega a todos los clientes sin haber andado antes en uno.
- **Lo que nadie puede prometer**: que el sitio de la provincia no se caiga. Si se cae, no se emite.
  Lo que sí hacemos es avisarle al chofer al instante, guardar su pedido y emitirlo solo cuando vuelve.

Cómo se llega a eso (cada punto está detallado abajo):

1. **Antes de que exista el error**: tests de cada pedido real (con respuestas guardadas), prueba de
   que una empresa no ve a otra, y revisión de seguridad en cada PR.
2. **Antes de que llegue a todos**: cada cambio corre primero en Hormiserv (canario) y vuelve atrás
   solo si algo sube.
3. **Antes de que el cliente lo note**: prueba sintética cada 15 minutos, detector de cambios en el
   sitio provincial y alarma si un pedido tarda más de lo normal. El aviso nos llega a nosotros
   antes que al chofer.
4. **Después**: cada error se convierte en un test nuevo, así no vuelve a pasar.

Meta medible: 99,9 % de los pedidos emitidos sin intervención humana en horario de trabajo,
contando solo fallas nuestras.

### 3.1 Ver todo (detectar)

- **Sentry** (registro de errores): cada error del bot queda anotado con empresa, pedido y qué pasó,
  sin datos personales. El plugin ya está instalado; falta autorizarlo.
- **Chequeo de vida cada minuto** (Better Stack o UptimeRobot): ¿responde el bot?, ¿responde el sitio
  provincial?
- **Prueba sintética cada 15 minutos**: entra al sistema con una cuenta de prueba y lista guías (solo
  leer, nunca emitir). Si el sitio cambió la forma de sus respuestas, salta la alarma antes de que
  falle un chofer.
- **Detector de cambios de la API**: compara cada respuesta con los ejemplos guardados en la fase 0.
  Un campo nuevo o que falta = aviso.
- Tablero con guías emitidas, trabadas y tiempo de respuesta, por empresa.

### 3.2 Arreglar solo lo que es seguro arreglar solo

| Situación | Qué hace el sistema solo |
|---|---|
| El sitio provincial no responde | Reintenta con esperas crecientes, avisa a los choferes afectados, pausa la cola de esa hora y la retoma sola |
| Se venció la sesión del sistema | Vuelve a entrar con la clave de esa empresa |
| La clave de una empresa dejó de andar | Pausa esa empresa (no las demás) y le avisa al dueño para que la cambie |
| Un deploy nuevo da errores | Vuelve solo a la versión anterior (despliegue azul/verde) |
| Una empresa genera muchos errores | La aísla con un interruptor (feature flag) sin afectar al resto |

### 3.3 Arreglos de código con IA, con barandas

1. Sentry agrupa el error y abre un issue en GitHub con el detalle.
2. Una rutina de Claude Code en la nube toma el issue, escribe primero un **test que reproduce el
   error** con las respuestas guardadas, después el arreglo, y abre un PR.
3. La CI corre todos los tests, incluido el de "una empresa no ve a otra".
4. **Merge automático solo si**: CI en verde, cambio chico, y no toca emisión, claves, permisos ni
   cobros. Si toca algo de eso, queda esperando que Marcelo apruebe desde el celular.
5. Se despliega primero a Hormiserv (canario) durante 30 minutos; si no hay errores, a todos.
6. Si después de desplegar suben los errores, vuelve solo atrás y reabre el issue.

Lo que **nunca** se automatiza: emitir guías de prueba (son reales), cambiar claves de clientes,
borrar datos.

### 3.4 Personas de guardia

- Horario crítico: lunes a sábado de 7 a 22 (cuando se emiten guías). Fuera de eso, solo alarmas
  graves.
- Alarma grave = mensaje a un grupo de guardia de Telegram y, si nadie responde en 10 minutos,
  llamada (Better Stack lo hace).
- Hacen falta al menos dos personas que sepan reiniciar y volver atrás un deploy. Un manual corto
  (runbook) por cada alarma.
- Promesa al cliente realista: "respuesta en 30 minutos en horario de trabajo", no "nunca se cae":
  si el sitio provincial se cae, nadie puede emitir.

---

## Fase 3b · Base legal y de multas (módulo "¿Cuánto me cuesta?")

Pedido de Marcelo (12/11/2026): que cada cantera sepa **de antemano cuánto le cuesta cada tipo de
infracción**, con la ley siempre al día y revisada por agentes especialistas.

Es como un manual de tránsito que se actualiza solo y que te dice el precio de cada multa en pesos de
hoy.

### Lo que ya se sabe (Ley 9529, Código de Procedimiento Minero de Mendoza, 23/4/2024)

- **Arts. 190 a 195**: toda carga de minerales o áridos que se transporta o vende en la provincia
  necesita guía; la completa el productor "o toda persona autorizada que transporte"; se entrega solo
  a inscriptos en el Registro de Productores Mineros; hay guía interna para mina y planta del mismo
  dueño sin pasar por rutas.
- **Art. 203, incisos i) y j)**: son infracción transportar o vender sin guía, negarse a mostrarla, y
  entregar, transportar, comprar o recibir con guías vencidas, adulteradas o con datos falsos.
- **Art. 204**: sanciones posibles: apercibimiento, multa, suspensión, clausura e inhabilitación en
  el registro. **La unidad de multa es el canon minero de exploración de primera categoría** vigente
  al momento de la multa.
- **Art. 205**: reincidencia dentro de 2 años = la multa puede subir hasta 50 %.
- **Valor de la unidad (comprobado el 12/11/2026)**: la Resolución 101/2025 de la Secretaría de Minería
  **de la Nación** (03/12/2025, rige para 2026) fija el canon de "concesiones provisorias de exploración
  o cateo de 1.ª y 2.ª categoría" (art. 215 inc. 3 del Código de Minería) en **$ 90.381,06** por unidad
  de medida. Es la mejor candidata a "unidad de multa" del art. 204, pero **hay que confirmarlo con la
  Dirección de Minería**. Otros valores de la misma resolución: primera categoría $ 17.740,09 por
  pertenencia; segunda categoría $ 8.963,42.
- **Sigue faltando**: cuántas unidades vale cada infracción (mínimo y máximo). No está en la Ley 9529
  publicada en SAIJ; puede estar en una reglamentación de la Dirección. Sin eso no hay monto en pesos.
- **El costo de la guía** (art. 193, "previo pago del valor") en Mendoza: no encontrado todavía.

### Anexo de DeepSeek (revisado el 12/11/2026): no usar como fuente

Marcelo pasó un "Anexo al Código de Procedimiento Minero" armado con DeepSeek. Comprobado contra las
fuentes oficiales:

| Qué dice el anexo | Qué es en realidad |
|---|---|
| Tiene forma de ley (arts. 240 a 248, "Título XVIII", firmas de legisladores, "registrada bajo el N° 9529 – Anexo I") | **No existe.** La Ley 9529 termina en el art. 239 y no tiene ese anexo. Las firmas son de personas reales: no mostrarlo nunca como documento oficial |
| Unidad de multa $ 90.381,06, "Resolución 101/2025 de la Secretaría de Minería de Mendoza" | El número es correcto, pero la resolución es **nacional**, no de Mendoza |
| Canon primera categoría $ 17.740,09 | Correcto (misma resolución nacional) |
| Reincidencia hasta 50 % dentro de 2 años | Correcto (art. 205). El "HCD" que cita es la Cámara de Diputados, no un Concejo Deliberante |
| Multa de hasta 10 veces el canon por no depositar lo de inspecciones | Correcto (art. 25 inc. b) |
| Valores de las guías ($ 2.852 arena silícea, $ 315 arena, $ 175 ripio, etc.), "actualizados por gasoil" | **Son de Entre Ríos**, no de Mendoza (Dirección de Desarrollo Minero de Entre Ríos, Boletín Oficial N° 28.250, nota de APFDigital del 06/01/2026) |
| Registro de Infractores (art. 213) | No comprobado |

Lección para la base legal: los modelos inventan formato oficial y mezclan provincias. Por eso cada
dato entra con su fuente oficial enlazada y lo revisa una persona (ver "Cómo funciona por dentro").

### Qué entra en la base

| Fuente | Para qué |
|---|---|
| Ley 9529 y sus modificaciones (ej. Ley 9544) | Obligaciones, infracciones y sanciones |
| Resoluciones de la Dirección de Minería (192/24, conjunta 461/25, 500/26 y las que salgan) | Reglas del día a día |
| Ley impositiva de cada año | Valor de la unidad de multa (canon) y precio de las guías |
| Código de Minería de la Nación | Marco general |
| Ley de Tránsito 24.449 (pesos y dimensiones) | Multas de balanza: el bot ya controla 42 / 45 t |
| Normas de otras provincias | Cuando un camión cruza (visado de guías) |

### Cómo funciona por dentro

1. **Entrada en cualquier formato**: PDF del Boletín Oficial, Word, página web, foto de un acta. Todo
   se pasa a texto con `markitdown` (ya instalado) y se guarda con su fuente, fecha y una huella
   (hash) para saber si cambió.
2. **Seguimiento**: un robot mira todos los días el Boletín Oficial de Mendoza y la web de Minería
   (búsqueda con `firecrawl_gov_search`). Si sale algo con "minería", "guía de tránsito", "áridos" o
   "canon", lo baja y avisa.
3. **Cada artículo con vigencia**: "desde" y "hasta". Así se puede responder "¿cuánto costaba en
   marzo?" y nunca se mezcla una norma vieja con una nueva.
4. **Revisión por agentes especialistas** antes de publicar un cambio:
   - **Legal**: qué cambió, a quién afecta, qué artículo reemplaza.
   - **Económico**: convierte unidades a pesos con el valor del año y estima el costo para una
     cantera chica, mediana y grande.
   - **Datos personales**: que nada de lo que se carga tenga datos de personas.
   - **Fiscal (el que busca el error)**: intenta probar que los otros se equivocaron. Es la idea del
     "tribunal de 4 agentes" de la biblioteca AIQ, y se puede armar con la skill `ecc:council`.
   - **Juez**: junta todo y marca lo que no está seguro.
5. **Un abogado humano firma** antes de que llegue al cliente. Los agentes ayudan a leer rápido; no
   reemplazan al abogado. Cada respuesta del bot dice "orientativo, no es asesoramiento legal" y cita
   artículo, fuente y fecha.

### Qué ve el cliente

- `/multas` en el bot: lista de infracciones con el rango en pesos de hoy y el artículo.
- `/multa sin guía` (o cualquier texto): la más parecida, con su costo y cómo evitarla.
- **Prevención** antes de emitir: si una guía se arma con algo que sería infracción (peso de más,
  guía vencida, destino fuera de la provincia sin visado), el bot avisa y dice cuánto costaría.
- Aviso a cada cantera cuando cambia una norma que la toca.

---

## Fase 3c · Buenas prácticas con los datos

Los datos de las canteras y de sus choferes son prestados: hay que cuidarlos como si fueran plata
ajena.

- **Juntar lo mínimo**: solo lo que hace falta para emitir la guía. Nada de fotos de DNI, domicilios
  ni teléfonos si no se usan.
- **Cifrado** en la base, en las copias de seguridad y en el viaje (HTTPS). Las claves del sistema
  provincial, con llave aparte (fase 2).
- **Cada uno ve lo suyo**: roles por empresa (dueño, ayudante, chofer), como ya hace `/permiso`.
- **Registro de quién hizo qué**: cada emisión, cambio de flota y acceso a datos queda anotado y no
  se puede borrar.
- **Los agentes de IA no ven DNIs ni nombres**: se les pasa la información con códigos en lugar de
  datos personales (seudonimizar). Los datos de los clientes no se usan para entrenar modelos.
- **Logs sin datos personales**: Sentry y el monitoreo reciben IDs, nunca DNI ni claves.
- **Plazos de borrado**: ya se borran pedidos de más de 60 días; fijar por contrato cuánto se guarda
  cada cosa y borrarlo solo.
- **Derechos de las personas** (Ley 25.326): un chofer puede pedir ver, corregir o borrar sus datos.
  Hace falta un comando o un mail para eso, con plazo de respuesta.
- **Inscripción de la base de datos** ante la AAIP y política de privacidad publicada.
- **Plan de incidentes**: si algo se filtra, a quién se avisa, en cuánto tiempo y qué se rota.
- **Salida del cliente**: si una cantera se va, se le entrega todo en un archivo y se borra lo demás.
- **Prueba de ataque** antes de abrir al público: skills `security-review`, `owasp-top-10-testing`,
  `penetration-testing-with-strix` (ya instaladas), siempre sobre nuestro propio sistema.

---

## Cosas que se suelen olvidar

- **Si a Marcelo le pasa algo**: el sistema tiene que poder seguir. Documentación al día, una segunda
  persona que sepa operarlo y las claves de acceso guardadas en un lugar seguro que esa persona
  conozca.
- **Marca y dominio**: registrar el nombre en el INPI y comprar el dominio antes de anunciarlo.
- **Seguro**: responsabilidad civil profesional y, si se consigue, ciberseguro.
- **Facturación electrónica** (ARCA) y precios en pesos con ajuste por inflación en el contrato.
- **Dependencia de Telegram**: si un cliente exige WhatsApp, la API de WhatsApp Business cobra por
  conversación. Tenerlo calculado.
- **Choferes que leen poco**: aceptar mensajes de voz y responder con audio corto.
- **Transportistas de otras provincias** y el visado de guías: otro mercado posible.
- **Soporte**: horario, canal y tiempos de respuesta escritos en el contrato.

---

## Herramientas que se pueden aprovechar

Revisado el 12/11/2026 con los adjuntos de Marcelo y lo que ya está instalado.

**Ya instaladas en esta PC**

| Para qué | Herramienta |
|---|---|
| Pasar PDF y Word de leyes a texto | `markitdown` |
| Buscar normas y el Boletín Oficial | `firecrawl_gov_search`, `deep-research` |
| Agentes que discuten entre sí (legal, económico, fiscal, juez) | `ecc:council`, `superpowers:dispatching-parallel-agents` |
| Riesgos y cumplimiento | `operations:risk-assessment`, `operations:compliance-tracking` |
| Seguridad y pruebas de ataque | `security-review`, `owasp-top-10-testing`, `penetration-testing-with-strix`, `security-scan` |
| Errores 24/7 | plugin de Sentry (falta autorizarlo con `/mcp`) |
| Reels para Instagram y TikTok (fase 5) | `becario-reels` (venía en el zip; ya estaba instalada) |
| Mapa del código para la auditoría | `graphify` |

**De la biblioteca AIQ (son links de Drive: hay que bajarlos para usarlos)**

- *El tribunal de 4 agentes* (defensor, fiscal, inversor, juez): para la revisión legal y para validar
  la idea antes de construir.
- *Buscador de clientes en Google Maps* (Places API) y *el prompt de los 250 clientes*: para la lista
  de canteras de la fase 1.
- *Seguridad antes de entregar* y *Shannon y PentAGI*: chequeos y pruebas de ataque antes de abrir.
- *Mi Jarvis en Telegram* (Telegram + Supabase + Claude Code): arquitectura parecida a la de la fase 2.
- *El arnés de 12 agentes*: cómo repartir trabajo entre agentes.
- Ojo: *Vibe Prospecting* cierra el 02/12/2026.

**Del PDF "que tu IA no se olvide"**: es un mod (auto-handoff) para que los chats largos de Claude
Code no pierdan el hilo. El zip no venía adjunto (está en un link de Drive). Claude Code ya resume
solo cuando el chat se llena, y el proyecto guarda lo importante en la memoria y en `privado/`, así
que no hace falta para este plan.

---

## Fase 4 · Piloto (1 mes)

- 2 o 3 canteras conocidas, gratis a cambio de opinar. Idealmente de tamaños distintos.
- Cada una con su link y QR, su flota cargada por ellos mismos con la carga rápida
  (`/Equipo/Choferes`, `/Flota/Tractores`).
- Medir: guías emitidas, tiempo desde el pedido hasta el PDF, errores, preguntas que hicieron.
- Al final, encuesta corta y decisión: ¿siguen pagando?

---

## Fase 5 · Captar clientes y promocionar

### Contacto

- **Boca a boca minero**: Hormiserv ya trabaja con otras ripieras y transportistas (Frettes y otras).
  Son los primeros llamados.
- **Cámara empresaria minera de Mendoza** y la cámara de la construcción: pedir 15 minutos en una
  reunión de socios.
- **Capacitaciones de la Dirección de Minería** sobre la Guía de Tránsito: si Minería avala el bot,
  presentarlo ahí es el mejor canal posible.
- Visita en persona con el celular: mostrar en vivo un pedido de guía en 30 segundos convence más
  que cualquier folleto.

### Material

- Página web simple con el video de choferes, precios y un botón de WhatsApp para pedir demo.
- Los videos tutoriales y el flyer ya hechos, adaptados sin la marca Hormiserv.
- Caso Hormiserv: cuántas guías por mes, cuánto tiempo ahorra, cero multas (si es verdad, con números).
- Programa de referidos: un mes gratis por cada cantera que traigan.

### Precio (decisión de Marcelo)

Opciones a probar en las entrevistas: abono por camión por mes, abono fijo por cantera en escalones
(hasta 5, 15, 30 camiones) o precio por guía. Recomendación: **abono por escalón de camiones**, porque
es simple de explicar y no castiga al que emite mucho. Cobro con suscripción de Mercado Pago.

---

## Fase 6 · Despliegue final

Lista de alta de cada cantera nueva (de una a una, sin apuro):

1. Contrato y mandato firmados, política de privacidad aceptada.
2. La cantera carga su clave del sistema provincial en un formulario seguro (nunca por chat).
3. Carga de flota con la carga rápida y prueba de `/direcciones`.
4. Primera guía real acompañada por teléfono.
5. Una semana de seguimiento; después pasa a soporte normal.

Soporte: `/mejora` sigue sirviendo para pedidos de cambio, ahora con la empresa en el issue.

---

## Cronograma tentativo

| Semanas | Qué |
|---|---|
| 1 a 3 | Fase 0 (auditoría) y fase 1 (mercado), en paralelo |
| 4 | Decisión: seguir o no, según Minería, legal y entrevistas |
| 5 a 10 | Fase 2 (arquitectura nueva), fase 3 (monitoreo y arreglos automáticos) y fase 3c (datos) |
| 6 a 12 | Fase 3b (base legal y de multas), con el abogado revisando |
| 11 | Migración de Hormiserv al sistema nuevo |
| 12 a 15 | Fase 4 (piloto con 2 o 3 canteras) |
| 16 en adelante | Fase 5 y 6: ventas y altas de a una o dos por semana |

## Cómo saber si va bien

- Guías emitidas por mes y por empresa.
- Tiempo desde que el chofer pide hasta que tiene el PDF (meta: menos de 3 minutos).
- Porcentaje de pedidos que se traban por culpa nuestra (meta: menos del 1%).
- Errores arreglados solos vs. con persona.
- Canteras que pagan y canteras que se van.

## Decisiones que son de Marcelo

1. ~~Hablar con la Dirección de Minería antes de vender~~: **decidido, sí** (12/11/2026). Falta la fecha.
1. Qué abogado revisa la base legal y firma los contratos.
2. Con qué figura se factura.
3. Precio y si el piloto es gratis.
4. Quiénes hacen la guardia de alarmas graves.
5. Presupuesto mensual para infraestructura y monitoreo.
