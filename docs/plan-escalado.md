# Plan de escalado: de bot de Hormiserv a app para las canteras de Mendoza

Escrito el 12/11/2026. Es un plan, no algo hecho: nada de esto está construido todavía.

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

- Reunión con la Dirección de Minería: contar qué hace el bot, pedir que lo validen y preguntar si
  hay o habrá una API oficial o un usuario "autorizado" por empresa.
- Datos personales (Ley 25.326): el bot guarda DNI, nombres e IDs de Telegram de choferes de otras
  empresas. Hace falta política de privacidad, consentimiento del chofer y evaluar la inscripción de
  la base de datos ante la AAIP.
- Forma de facturar: monotributo, SRL nueva o dentro de Hormiserv. Define precios con o sin IVA.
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
| Textos con "HORMISERV SRL", lugares y alias propios | Hay que pasarlos a la configuración de cada empresa |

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
| 5 a 10 | Fase 2 (arquitectura nueva) y fase 3 (monitoreo y arreglos automáticos) |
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

1. Hablar con la Dirección de Minería antes de vender (recomendado: sí, primero).
2. Con qué figura se factura.
3. Precio y si el piloto es gratis.
4. Quiénes hacen la guardia de alarmas graves.
5. Presupuesto mensual para infraestructura y monitoreo.
