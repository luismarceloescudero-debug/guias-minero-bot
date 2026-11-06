// Despertador del bot de guías (Cloudflare Worker).
//
// Las tareas programadas de GitHub Actions se atrasan o se saltean (el 29/10 corrió 1 de ~16 veces).
// Este Worker corre cada minuto con el cron de Cloudflare: si hay mensajes nuevos en Telegram y el bot
// no está corriendo, arranca el workflow `bot` en GitHub. El bot sigue siendo el de siempre.
//
// Mira Telegram con getUpdates SIN offset: así no marca nada como leído (Telegram solo confirma un
// mensaje cuando se pide con un offset mayor), y el bot los recibe igual.
//
// Secretos (wrangler secret put): TELEGRAM_TOKEN, GITHUB_TOKEN (token fine-grained solo de este repo,
// permiso Actions: lectura y escritura). Variable: REPO (en wrangler.toml).

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(revisar(env));
  },

  // GET / → solo mira y cuenta, para chequear que el Worker está vivo. NO arranca nada: la URL del
  // Worker es pública, así que si arrancara, cualquiera podría hacer correr el bot todas las veces que
  // quisiera y quemar los minutos de GitHub Actions.
  async fetch(request, env) {
    if (new URL(request.url).pathname !== "/") return new Response("No existe", { status: 404 });
    return Response.json(await revisar(env, fetch, false));
  },
};

export async function revisar(env, http = fetch, arrancar = true) {
  const tg = await http(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/getUpdates?limit=1&timeout=0`);
  const datos = await tg.json();
  if (!datos.ok) return { accion: "error", detalle: `Telegram: ${datos.description || tg.status}` };
  if (!datos.result.length) return { accion: "nada", detalle: "sin mensajes nuevos" };

  const gh = {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "guias-minero-despertador",
  };
  const base = `https://api.github.com/repos/${env.REPO}/actions/workflows/bot.yml`;

  // Si ya hay una corrida en marcha o esperando, esa va a tomar los mensajes: no se gasta otra.
  const runs = await http(`${base}/runs?per_page=5`, { headers: gh });
  if (!runs.ok) return { accion: "error", detalle: `GitHub runs: HTTP ${runs.status}` };
  const activas = (await runs.json()).workflow_runs.filter((r) => r.status !== "completed");
  if (activas.length) return { accion: "esperar", detalle: `ya hay ${activas.length} corrida(s) activa(s)` };

  if (!arrancar) return { accion: "arrancaria", detalle: "hay mensajes nuevos y ninguna corrida activa" };

  const d = await http(`${base}/dispatches`, { method: "POST", headers: gh, body: JSON.stringify({ ref: "main" }) });
  if (d.status !== 204) return { accion: "error", detalle: `GitHub dispatch: HTTP ${d.status} ${await d.text()}` };
  return { accion: "arrancado", detalle: "mensajes nuevos: se arrancó el bot" };
}
