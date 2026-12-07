// Despertador y portero del bot de guías (Cloudflare Worker).
//
// El bot corre en GitHub Actions y tarda 20 a 40 segundos en arrancar. Para que el chofer no se quede
// mirando un botón que no hace nada, Telegram le manda cada mensaje AL INSTANTE a este Worker (webhook):
//   1. Si es un botón, el Worker contesta enseguida "⏳ Recibido, aguardá" y cambia los botones por uno
//      solo, "⏳ En proceso… aguardá" (así no se toca diez veces). Si es un mensaje en privado, muestra
//      "escribiendo…".
//   2. Lo guarda en una cola (base D1 `COLA`) y arranca el workflow `bot` en GitHub si no está corriendo.
//   3. El bot lee la cola con GET /cola?offset=N, igual que leería getUpdates de Telegram: el offset
//      confirma (y borra) lo ya procesado.
//
// El cron de cada minuto queda de respaldo: si quedó algo en la cola (o en Telegram, si el webhook no
// está puesto) y el bot no corre, lo arranca. También lo rearranca cada pocos minutos si la última
// corrida dejó pedidos esperando a que vuelva la página de Minería (paso "Quedan guias para reintentar").
//
// Volver atrás (sin webhook): deleteWebhook en Telegram y borrar el secreto COLA_URL de GitHub. Con eso el
// bot vuelve a leer getUpdates y este cron vuelve a mirar Telegram sin marcar nada como leído.
//
// Secretos (wrangler secret put): TELEGRAM_TOKEN, GITHUB_TOKEN (fine-grained, solo este repo, Actions
// lectura y escritura), COLA_CLAVE (la misma va al webhook de Telegram y al secreto COLA_CLAVE de GitHub).
// Variable: REPO. Base D1: COLA (wrangler.toml; tablas en cola.sql). También guarda el estado del bot
// (GET/PUT /estado, con COLA_CLAVE).

export const VUELTAS = 4;              // miradas por minuto del cron
export const ENTRE_VUELTAS_MS = 15000; // cada 15 segundos
export const REINTENTO_MIN = 3;        // minutos entre reintentos con la página de Minería caída
export const REINTENTO_MAX_MIN = 240;  // después de esto el bot ya se rindió: no se insiste
export const ARRANQUE_RECIENTE_S = 60; // un arranque pedido hace menos que esto todavía no figura en GitHub
export const ESPERA_MAX_S = 25;        // lo más que GET /cola espera mensajes nuevos
export const ESPERA_BOTON = "⏳ En proceso… aguardá";
const AVISO_BOTON = "⏳ Recibido. Lo estoy procesando, aguardá unos segundos…";
const AVISO_REPETIDO = "⏳ Ya lo recibí. Aguardá, en unos segundos te contesto.";

const dormirMs = (ms) => new Promise((r) => setTimeout(r, ms));

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(vueltas(env));
  },

  // http y dormir se pueden cambiar solo en las pruebas.
  async fetch(request, env, ctx, http = fetch, dormir = dormirMs) {
    const url = new URL(request.url);
    if (url.pathname === "/telegram" && request.method === "POST") return webhook(request, env, ctx, http);
    if (url.pathname === "/cola" && request.method === "GET") return cola(request, url, env, dormir);
    if (url.pathname === "/webhook" && request.method === "POST") return enchufar(request, url, env, http);
    if (url.pathname === "/estado" && (request.method === "GET" || request.method === "PUT")) return estado(request, env);
    // GET / → solo mira, para chequear que el Worker está vivo. NO arranca nada: la URL es pública.
    if (url.pathname === "/" && request.method === "GET") return Response.json(await revisar(env, http, false));
    return new Response("No existe", { status: 404 });
  },
};

// ---------- entrada de Telegram ----------

async function webhook(request, env, ctx, http) {
  // Telegram manda la clave que se le dio en setWebhook(secret_token): sin ella, cualquiera podría meter
  // mensajes falsos en la cola.
  if (!env.COLA_CLAVE || request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.COLA_CLAVE) {
    return new Response("No", { status: 403 });
  }
  const u = await request.json();
  if (!Number.isInteger(u.update_id)) return new Response("ok");
  // Primero se guarda: si algo de lo que sigue falla, el bot igual lo va a leer.
  await env.COLA.prepare("INSERT OR IGNORE INTO cola (id, cuerpo) VALUES (?, ?)").bind(u.update_id, JSON.stringify(u)).run();
  ctx.waitUntil(Promise.allSettled([atender(env, u, http), despertar(env, http)]));
  return new Response("ok");
}

// El aviso al instante. Solo cuando es seguro que el botón es de quien lo tocó: en privado, o en un grupo
// si el mensaje del bot responde al mensaje de esa persona. Lo demás lo resuelve el bot al arrancar.
export async function atender(env, u, http = fetch) {
  const api = (metodo, datos) => http(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/${metodo}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos),
  });
  const q = u.callback_query;
  if (q) {
    const m = q.message;
    const suyo = m && (m.chat?.type === "private" || m.reply_to_message?.from?.id === q.from?.id);
    if (!suyo) return "nada";
    if (q.data === "espera") {
      await api("answerCallbackQuery", { callback_query_id: q.id, text: AVISO_REPETIDO });
      return "ya_en_proceso";
    }
    await api("answerCallbackQuery", { callback_query_id: q.id, text: AVISO_BOTON });
    await api("editMessageReplyMarkup", { chat_id: m.chat.id, message_id: m.message_id,
      reply_markup: { inline_keyboard: [[{ text: ESPERA_BOTON, callback_data: "espera" }]] } });
    return "boton";
  }
  const msg = u.message;
  if (msg?.chat?.type === "private") {
    await api("sendChatAction", { chat_id: msg.chat.id, action: "typing" });
    return "escribiendo";
  }
  return "nada";
}

// Arranca el bot si no corre. Varios mensajes seguidos no piden varias corridas: la recién pedida
// tarda unos segundos en figurar en GitHub, así que se anota cuándo se pidió.
async function despertar(env, http) {
  const ultimo = await env.COLA.prepare("SELECT valor FROM marca WHERE clave = 'arranque'").first();
  if (ultimo && Date.now() - ultimo.valor < ARRANQUE_RECIENTE_S * 1000) return { accion: "esperar" };
  const r = await revisar(env, http, true, false, true);
  if (r.accion === "arrancado") {
    await env.COLA.prepare("INSERT OR REPLACE INTO marca (clave, valor) VALUES ('arranque', ?)").bind(Date.now()).run();
  }
  return r;
}

// POST /webhook?poner=1 (o ?poner=0 para volver atrás), con la clave del bot: el Worker le pide a Telegram
// que le mande los mensajes a él (setWebhook) o que deje de hacerlo (deleteWebhook). Así el token del bot
// nunca sale de los secretos del Worker. Los mensajes que esperaban no se pierden en ninguno de los dos casos.
async function enchufar(request, url, env, http) {
  if (!env.COLA_CLAVE || request.headers.get("Authorization") !== `Bearer ${env.COLA_CLAVE}`) {
    return new Response("No", { status: 403 });
  }
  const tg = `https://api.telegram.org/bot${env.TELEGRAM_TOKEN}`;
  const post = (metodo, datos) => http(`${tg}/${metodo}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos),
  });
  const r = url.searchParams.get("poner") === "0"
    ? await post("deleteWebhook", { drop_pending_updates: false })
    : await post("setWebhook", { url: `${url.origin}/telegram`, secret_token: env.COLA_CLAVE,
                                 allowed_updates: ["message", "callback_query"], drop_pending_updates: false });
  const d = await r.json();
  const info = await (await http(`${tg}/getWebhookInfo`)).json();
  const { url: destino = "", pending_update_count = 0, last_error_message = "" } = info.result || {};
  return Response.json({ ok: d.ok, descripcion: d.description, webhook: destino, pendientes: pending_update_count,
                         ultimo_error: last_error_message });
}

// ---------- la cola que lee el bot (como getUpdates) ----------

async function cola(request, url, env, dormir) {
  if (!env.COLA_CLAVE || request.headers.get("Authorization") !== `Bearer ${env.COLA_CLAVE}`) {
    return new Response("No", { status: 403 });
  }
  const offset = parseInt(url.searchParams.get("offset") || "0", 10) || 0;
  const espera = Math.min(Math.max(parseInt(url.searchParams.get("espera") || "0", 10) || 0, 0), ESPERA_MAX_S);
  await env.COLA.prepare("DELETE FROM cola WHERE id < ?").bind(offset).run();
  // Espera larga (long poll): mira una vez por segundo hasta `espera` segundos.
  for (let i = 0; ; i++) {
    const { results } = await env.COLA.prepare("SELECT id, cuerpo FROM cola WHERE id >= ? ORDER BY id LIMIT 100")
      .bind(offset).all();
    if (results.length || i >= espera) {
      return Response.json({ ok: true, result: results.map((f) => JSON.parse(f.cuerpo)) });
    }
    await dormir(1000);
  }
}

// ---------- el estado del bot (choferes, canteras, pedidos) ----------
// Vive acá y no en el repo: el repo es público (Actions gratis) y el estado tiene DNI y nombres.
// GET devuelve el JSON tal cual; PUT lo reemplaza. Un PUT que no es un estado válido se rechaza, para que
// una corrida rota nunca pise el estado bueno con uno vacío.

async function estado(request, env) {
  if (!env.COLA_CLAVE || request.headers.get("Authorization") !== `Bearer ${env.COLA_CLAVE}`) {
    return new Response("No", { status: 403 });
  }
  if (request.method === "GET") {
    const f = await env.COLA.prepare("SELECT json FROM estado WHERE clave = 'bot'").first();
    if (!f) return new Response("Sin estado", { status: 404 });
    return new Response(f.json, { headers: { "Content-Type": "application/json; charset=utf-8" } });
  }
  const texto = await request.text();
  let d;
  try { d = JSON.parse(texto); } catch { return new Response("JSON inválido", { status: 400 }); }
  if (!d || typeof d !== "object" || !Number.isInteger(d.offset) || typeof d.choferes !== "object") {
    return new Response("No parece el estado del bot", { status: 400 });
  }
  await env.COLA.prepare("INSERT OR REPLACE INTO estado (clave, json, actualizado) VALUES ('bot', ?, ?)")
    .bind(texto, Date.now()).run();
  return Response.json({ ok: true, bytes: texto.length });
}

// ---------- el cron (respaldo) ----------

export async function vueltas(env, http = fetch, dormir = dormirMs) {
  let r;
  for (let i = 0; i < VUELTAS; i++) {
    if (i) await dormir(ENTRE_VUELTAS_MS);
    r = await revisar(env, http, true, i === 0);
    if (r.accion !== "nada") break; // arrancó, ya corre o hubo un error: hasta el próximo minuto
  }
  return r;
}

export async function revisar(env, http = fetch, arrancar = true, mirarReintento = true, hayMensajes = false) {
  const gh = {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "guias-minero-despertador",
  };
  const repo = `https://api.github.com/repos/${env.REPO}/actions`;
  const base = `${repo}/workflows/bot.yml`;

  // Si ya hay una corrida en marcha o esperando, esa va a tomar los mensajes: no se gasta otra.
  const runs = await http(`${base}/runs?per_page=5`, { headers: gh });
  if (!runs.ok) return { accion: "error", detalle: `GitHub runs: HTTP ${runs.status}` };
  const lista = (await runs.json()).workflow_runs;
  const activas = lista.filter((r) => r.status !== "completed");
  if (activas.length) return { accion: "esperar", detalle: `ya hay ${activas.length} corrida(s) activa(s)` };

  const arranque = async (que) => {
    if (!arrancar) return { accion: "arrancaria", detalle: que };
    const d = await http(`${base}/dispatches`, { method: "POST", headers: gh, body: JSON.stringify({ ref: "main" }) });
    if (d.status !== 204) return { accion: "error", detalle: `GitHub dispatch: HTTP ${d.status} ${await d.text()}` };
    return { accion: "arrancado", detalle: que };
  };

  if (hayMensajes) return arranque("mensaje recién llegado: se arrancó el bot");

  // Lo que quedó en la cola del webhook sin que el bot lo confirme.
  if (env.COLA) {
    const n = await env.COLA.prepare("SELECT COUNT(*) AS n FROM cola").first();
    if (n && n.n > 0) return arranque(`quedan ${n.n} mensaje(s) en la cola: se arrancó el bot`);
  }

  // Sin webhook: se mira Telegram sin offset (no marca nada como leído). Con webhook, Telegram contesta
  // 409 a getUpdates: no es un error, los mensajes llegan por la cola.
  const tg = await http(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/getUpdates?limit=1&timeout=0`);
  const datos = await tg.json();
  if (!datos.ok && tg.status !== 409) return { accion: "error", detalle: `Telegram: ${datos.description || tg.status}` };
  if (datos.ok && datos.result.length) return arranque("mensajes nuevos: se arrancó el bot");

  if (mirarReintento && (await quedanReintentos(lista[0], repo, gh, http))) {
    return arranque("pedidos esperando a la página de Minería: se arrancó el bot para reintentar");
  }
  return { accion: "nada", detalle: "sin mensajes nuevos" };
}

// ¿La última corrida terminó hace entre 3 minutos y 4 horas y marcó "Quedan guias para reintentar"?
async function quedanReintentos(ultima, repo, gh, http) {
  if (!ultima || ultima.status !== "completed") return false;
  const min = (Date.now() - Date.parse(ultima.updated_at)) / 60000;
  if (!(min >= REINTENTO_MIN && min <= REINTENTO_MAX_MIN)) return false;
  const r = await http(`${repo}/runs/${ultima.id}/jobs`, { headers: gh });
  if (!r.ok) return false;
  return (await r.json()).jobs.some((j) =>
    (j.steps || []).some((s) => s.name === "Quedan guias para reintentar" && s.conclusion === "success"));
}
