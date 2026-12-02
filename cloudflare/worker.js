// Despertador del bot de guías (Cloudflare Worker).
//
// Las tareas programadas de GitHub Actions se atrasan o se saltean (el 29/10 corrió 1 de ~16 veces).
// Este Worker corre cada minuto con el cron de Cloudflare y, dentro de ese minuto, mira 4 veces (cada 15
// segundos): si hay mensajes nuevos en Telegram y el bot no está corriendo, arranca el workflow `bot` en
// GitHub. Así un mensaje espera como mucho ~15 segundos a que arranque el bot, no un minuto entero.
//
// También lo vuelve a arrancar cada pocos minutos si la última corrida dejó pedidos esperando a que vuelva
// la página de Minería (el paso "Quedan guias para reintentar" del workflow corrió).
//
// Mira Telegram con getUpdates SIN offset: así no marca nada como leído (Telegram solo confirma un
// mensaje cuando se pide con un offset mayor), y el bot los recibe igual. Primero mira si el bot ya está
// corriendo: mientras corre, el bot escucha a Telegram y otro getUpdates al mismo tiempo le cortaría la
// escucha (HTTP 409).
//
// Secretos (wrangler secret put): TELEGRAM_TOKEN, GITHUB_TOKEN (token fine-grained solo de este repo,
// permiso Actions: lectura y escritura). Variable: REPO (en wrangler.toml).

export const VUELTAS = 4;              // miradas por minuto
export const ENTRE_VUELTAS_MS = 15000; // cada 15 segundos
export const REINTENTO_MIN = 3;        // minutos entre reintentos con la página de Minería caída
export const REINTENTO_MAX_MIN = 240;  // después de esto el bot ya se rindió: no se insiste

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(vueltas(env));
  },

  // GET / → solo mira y cuenta, para chequear que el Worker está vivo. NO arranca nada: la URL del
  // Worker es pública, así que si arrancara, cualquiera podría hacer correr el bot todas las veces que
  // quisiera y quemar los minutos de GitHub Actions.
  async fetch(request, env) {
    if (new URL(request.url).pathname !== "/") return new Response("No existe", { status: 404 });
    return Response.json(await revisar(env, fetch, false));
  },
};

export async function vueltas(env, http = fetch, dormir = (ms) => new Promise((r) => setTimeout(r, ms))) {
  let r;
  for (let i = 0; i < VUELTAS; i++) {
    if (i) await dormir(ENTRE_VUELTAS_MS);
    r = await revisar(env, http, true, i === 0);
    if (r.accion !== "nada") break; // arrancó, ya corre o hubo un error: hasta el próximo minuto
  }
  return r;
}

export async function revisar(env, http = fetch, arrancar = true, mirarReintento = true) {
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

  const tg = await http(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/getUpdates?limit=1&timeout=0`);
  const datos = await tg.json();
  if (!datos.ok) return { accion: "error", detalle: `Telegram: ${datos.description || tg.status}` };
  if (datos.result.length) return arranque("mensajes nuevos: se arrancó el bot");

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
