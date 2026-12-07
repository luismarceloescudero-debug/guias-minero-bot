// node --test cloudflare/worker.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import worker, { revisar, vueltas, atender, VUELTAS, ESPERA_BOTON } from "./worker.js";

const haceMin = (m) => new Date(Date.now() - m * 60000).toISOString();
const PASO = "Quedan guias para reintentar";

// D1 de mentira: entiende solo las consultas que usa el Worker.
class D1Falsa {
  constructor(ids = []) {
    this.filas = new Map(ids.map((id) => [id, JSON.stringify({ update_id: id })]));
    this.marca = 0;
  }
  prepare(sql) {
    const db = this;
    const hacer = (a) => ({
      async run() {
        if (sql.startsWith("INSERT OR IGNORE INTO cola")) { if (!db.filas.has(a[0])) db.filas.set(a[0], a[1]); }
        else if (sql.startsWith("DELETE FROM cola")) { for (const id of [...db.filas.keys()]) if (id < a[0]) db.filas.delete(id); }
        else if (sql.startsWith("INSERT OR REPLACE INTO marca")) db.marca = a[0];
        else if (sql.startsWith("INSERT OR REPLACE INTO estado")) db.estado = a[0];
        else throw new Error(`SQL inesperado ${sql}`);
        return { success: true };
      },
      async all() {
        if (!sql.startsWith("SELECT id, cuerpo FROM cola")) throw new Error(`SQL inesperado ${sql}`);
        const ids = [...db.filas.keys()].filter((id) => id >= a[0]).sort((x, y) => x - y);
        return { results: ids.map((id) => ({ id, cuerpo: db.filas.get(id) })) };
      },
      async first() {
        if (sql.startsWith("SELECT COUNT(*)")) return { n: db.filas.size };
        if (sql.startsWith("SELECT valor FROM marca")) return db.marca ? { valor: db.marca } : null;
        if (sql.startsWith("SELECT json FROM estado")) return db.estado ? { json: db.estado } : null;
        throw new Error(`SQL inesperado ${sql}`);
      },
    });
    return { bind: (...a) => hacer(a), ...hacer([]) };
  }
}

const envCon = (cola) => ({ TELEGRAM_TOKEN: "t", GITHUB_TOKEN: "g", REPO: "o/r", COLA_CLAVE: "secreta", COLA: cola });

function falso({ mensajes = [], corridas = [], dispatch = 204, pasos = [], webhook = false }) {
  const llamadas = [];
  const http = async (url, opts = {}) => {
    llamadas.push({ url, metodo: opts.method || "GET", cuerpo: opts.body ? JSON.parse(opts.body) : null });
    if (url.includes("/getUpdates")) {
      assert.ok(!url.includes("offset"), "no debe marcar mensajes como leídos");
      if (webhook) return Response.json({ ok: false, description: "Conflict: can't use getUpdates method while webhook is active" }, { status: 409 });
      return Response.json({ ok: true, result: mensajes });
    }
    if (url.includes("api.telegram.org")) return Response.json({ ok: true, result: true });
    if (url.endsWith("/runs?per_page=5")) return Response.json({ workflow_runs: corridas });
    if (url.endsWith("/jobs")) return Response.json({ jobs: [{ steps: pasos }] });
    if (url.endsWith("/dispatches")) return new Response(null, { status: dispatch });
    throw new Error(`URL inesperada ${url}`);
  };
  const telegram = () => llamadas.filter((l) => l.url.includes("/getUpdates")).length;
  const arranques = () => llamadas.filter((l) => l.url.endsWith("/dispatches")).length;
  const metodo = (m) => llamadas.filter((l) => l.url.endsWith(`/${m}`));
  return { http, llamadas, telegram, arranques, metodo };
}

const env = envCon(new D1Falsa());

// ---------- el cron (respaldo) ----------

test("sin mensajes no arranca nada", async () => {
  const f = falso({});
  assert.equal((await revisar(env, f.http)).accion, "nada");
  assert.equal(f.arranques(), 0);
});

test("con mensajes en Telegram y sin corridas activas arranca el bot", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], corridas: [{ status: "completed", updated_at: haceMin(1) }] });
  assert.equal((await revisar(env, f.http)).accion, "arrancado");
  assert.ok(f.llamadas.some((l) => l.url.endsWith("/dispatches") && l.metodo === "POST"));
});

test("con mensajes en la cola del Worker (modo webhook) arranca el bot", async () => {
  const f = falso({ webhook: true, corridas: [{ status: "completed", updated_at: haceMin(1) }] });
  assert.equal((await revisar(envCon(new D1Falsa([7])), f.http)).accion, "arrancado");
  assert.equal(f.telegram(), 0, "con la cola llena no hace falta preguntarle a Telegram");
});

test("en modo webhook, cola vacía: el 409 de getUpdates no es un error", async () => {
  const f = falso({ webhook: true });
  assert.equal((await revisar(env, f.http)).accion, "nada");
});

test("con una corrida en marcha no arranca otra ni le corta la escucha a Telegram", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], corridas: [{ status: "in_progress" }] });
  assert.equal((await revisar(env, f.http)).accion, "esperar");
  assert.equal(f.arranques(), 0);
  assert.equal(f.telegram(), 0, "mientras el bot corre, un getUpdates le daría HTTP 409");
});

test("si GitHub rechaza el arranque lo informa", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], dispatch: 403 });
  assert.equal((await revisar(env, f.http)).accion, "error");
});

test("mirar sin arrancar (la URL publica) nunca dispara el workflow", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], corridas: [{ status: "completed" }] });
  assert.equal((await revisar(env, f.http, false)).accion, "arrancaria");
  assert.equal(f.arranques(), 0);
});

test("pagina de Mineria caida: rearranca el bot a los pocos minutos para reintentar", async () => {
  const f = falso({ corridas: [{ id: 7, status: "completed", updated_at: haceMin(4) }],
                    pasos: [{ name: PASO, conclusion: "success" }] });
  assert.equal((await revisar(env, f.http)).accion, "arrancado");
});

test("sin pedidos esperando no rearranca", async () => {
  const f = falso({ corridas: [{ id: 7, status: "completed", updated_at: haceMin(4) }],
                    pasos: [{ name: PASO, conclusion: "skipped" }] });
  assert.equal((await revisar(env, f.http)).accion, "nada");
});

test("el reintento espera 3 minutos entre corridas y se rinde a las 4 horas", async () => {
  for (const m of [1, 300]) {
    const f = falso({ corridas: [{ id: 7, status: "completed", updated_at: haceMin(m) }],
                      pasos: [{ name: PASO, conclusion: "success" }] });
    assert.equal((await revisar(env, f.http)).accion, "nada", `a los ${m} min`);
    assert.ok(!f.llamadas.some((l) => l.url.endsWith("/jobs")));
  }
});

test("mira 4 veces por minuto y para apenas arranca", async () => {
  let dormidas = 0;
  const f = falso({});
  await vueltas(env, f.http, async () => { dormidas++; });
  assert.equal(f.telegram(), VUELTAS);
  assert.equal(dormidas, VUELTAS - 1);

  const g = falso({ mensajes: [{ update_id: 1 }] });
  await vueltas(env, g.http, async () => {});
  assert.equal(g.telegram(), 1);
  assert.equal(g.arranques(), 1);
});

// ---------- el aviso al instante (webhook) ----------

const CHOFER = 11;
const botonPrivado = (data = "si:abc") => ({
  update_id: 50,
  callback_query: { id: "q1", from: { id: CHOFER }, data,
                    message: { message_id: 9, chat: { id: CHOFER, type: "private" } } },
});

test("al tocar un botón: cartelito al instante y los botones pasan a '⏳ En proceso'", async () => {
  const f = falso({});
  assert.equal(await atender(env, botonPrivado(), f.http), "boton");
  const [resp] = f.metodo("answerCallbackQuery");
  assert.match(resp.cuerpo.text, /aguardá/);
  const [edit] = f.metodo("editMessageReplyMarkup");
  assert.equal(edit.cuerpo.message_id, 9);
  assert.deepEqual(edit.cuerpo.reply_markup.inline_keyboard, [[{ text: ESPERA_BOTON, callback_data: "espera" }]]);
});

test("tocar de nuevo el '⏳ En proceso' solo repite que aguarde", async () => {
  const f = falso({});
  assert.equal(await atender(env, botonPrivado("espera"), f.http), "ya_en_proceso");
  assert.match(f.metodo("answerCallbackQuery")[0].cuerpo.text, /aguardá/i);
  assert.equal(f.metodo("editMessageReplyMarkup").length, 0);
});

test("en un grupo, el botón de otro chofer no se toca (lo resuelve el bot)", async () => {
  const f = falso({});
  const u = { update_id: 51, callback_query: { id: "q2", from: { id: 99 }, data: "si:abc",
              message: { message_id: 9, chat: { id: -5, type: "group" }, reply_to_message: { from: { id: CHOFER } } } } };
  assert.equal(await atender(env, u, f.http), "nada");
  assert.equal(f.llamadas.length, 0);
  // el que pidió la guía sí recibe el aviso
  u.callback_query.from.id = CHOFER;
  assert.equal(await atender(env, u, falso({}).http), "boton");
});

test("un mensaje en privado muestra 'escribiendo…' mientras arranca el bot", async () => {
  const f = falso({});
  const u = { update_id: 52, message: { message_id: 3, chat: { id: CHOFER, type: "private" }, text: "guía a San Martín" } };
  assert.equal(await atender(env, u, f.http), "escribiendo");
  assert.equal(f.metodo("sendChatAction")[0].cuerpo.action, "typing");
});

// ---------- la entrada del webhook y la cola que lee el bot ----------

const pedir = (ruta, opts = {}) => new Request(`https://w.dev${ruta}`, opts);
const ctx = () => { const tareas = []; return { waitUntil: (p) => tareas.push(p), tareas }; };

test("webhook sin la clave de Telegram: 403 y no guarda nada", async () => {
  const db = new D1Falsa();
  const r = await worker.fetch(pedir("/telegram", { method: "POST", body: JSON.stringify(botonPrivado()) }), envCon(db), ctx());
  assert.equal(r.status, 403);
  assert.equal(db.filas.size, 0);
});

test("webhook: guarda en la cola, avisa al chofer y arranca el bot una sola vez", async () => {
  const db = new D1Falsa();
  const f = falso({ corridas: [{ status: "completed", updated_at: haceMin(5) }] });
  const e = envCon(db);
  const c = ctx();
  const r = await worker.fetch(pedir("/telegram", { method: "POST", headers: { "X-Telegram-Bot-Api-Secret-Token": "secreta" },
                                                    body: JSON.stringify(botonPrivado()) }), e, c, f.http);
  assert.equal(r.status, 200);
  await Promise.all(c.tareas);
  assert.ok(db.filas.has(50));
  assert.equal(f.metodo("answerCallbackQuery").length, 1);
  assert.equal(f.arranques(), 1);

  // otro mensaje enseguida: la corrida recién pedida todavía no figura en GitHub, pero no se pide otra
  const c2 = ctx();
  const u2 = { update_id: 53, message: { message_id: 4, chat: { id: CHOFER, type: "private" }, text: "hola" } };
  await worker.fetch(pedir("/telegram", { method: "POST", headers: { "X-Telegram-Bot-Api-Secret-Token": "secreta" },
                                          body: JSON.stringify(u2) }), e, c2, f.http);
  await Promise.all(c2.tareas);
  assert.equal(f.arranques(), 1);
  assert.equal(db.filas.size, 2);
});

test("cola: sin la clave del bot, 403", async () => {
  const r = await worker.fetch(pedir("/cola?offset=0"), envCon(new D1Falsa([1])), ctx());
  assert.equal(r.status, 403);
});

test("cola: el offset confirma lo leído (como getUpdates) y devuelve lo que falta", async () => {
  const db = new D1Falsa([3, 4, 5]);
  const r = await worker.fetch(pedir("/cola?offset=4&espera=0", { headers: { Authorization: "Bearer secreta" } }),
                               envCon(db), ctx());
  const d = await r.json();
  assert.equal(d.ok, true);
  assert.deepEqual(d.result.map((u) => u.update_id), [4, 5]);
  assert.deepEqual([...db.filas.keys()], [4, 5], "lo anterior al offset se borra");
});

test("enchufar el webhook: solo con la clave, apunta a /telegram con la clave secreta", async () => {
  const f = falso({});
  const sin = await worker.fetch(pedir("/webhook", { method: "POST" }), env, ctx(), f.http);
  assert.equal(sin.status, 403);
  assert.equal(f.llamadas.length, 0);

  const r = await worker.fetch(pedir("/webhook", { method: "POST", headers: { Authorization: "Bearer secreta" } }),
                               env, ctx(), f.http);
  assert.equal(r.status, 200);
  const [s] = f.metodo("setWebhook");
  assert.equal(s.cuerpo.url, "https://w.dev/telegram");
  assert.equal(s.cuerpo.secret_token, "secreta");
  assert.equal(s.cuerpo.drop_pending_updates, false, "los mensajes que esperaban no se pierden");

  const g = falso({});
  await worker.fetch(pedir("/webhook?poner=0", { method: "POST", headers: { Authorization: "Bearer secreta" } }),
                     env, ctx(), g.http);
  assert.equal(g.metodo("deleteWebhook").length, 1);
});

test("cola vacía con espera: espera y devuelve vacío", async () => {
  let dormidas = 0;
  const r = await worker.fetch(pedir("/cola?offset=1&espera=2", { headers: { Authorization: "Bearer secreta" } }),
                               envCon(new D1Falsa()), ctx(), fetch, async () => { dormidas++; });
  assert.deepEqual((await r.json()).result, []);
  assert.ok(dormidas >= 1);
});

test("estado: pide clave, rechaza uno roto y devuelve el que se guardó", async () => {
  const env = envCon(new D1Falsa());
  const con = (m, cuerpo, clave = "secreta") => worker.fetch(
    pedir("/estado", { method: m, body: cuerpo, headers: { Authorization: `Bearer ${clave}` } }), env, ctx());
  assert.equal((await con("GET", undefined, "otra")).status, 403);
  assert.equal((await con("PUT", "{}", "otra")).status, 403);
  assert.equal((await con("GET")).status, 404, "sin estado todavía");
  assert.equal((await con("PUT", "no es json")).status, 400);
  assert.equal((await con("PUT", "{}")).status, 400, "un estado vacío no pisa el bueno");
  const bueno = JSON.stringify({ offset: 5, choferes: { 1: "123" }, pedidos: {} });
  assert.equal((await con("PUT", bueno)).status, 200);
  const r = await con("GET");
  assert.equal(r.status, 200);
  assert.equal(await r.text(), bueno);
});
