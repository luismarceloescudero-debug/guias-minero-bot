// node --test cloudflare/worker.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { revisar, vueltas, VUELTAS } from "./worker.js";

const env = { TELEGRAM_TOKEN: "t", GITHUB_TOKEN: "g", REPO: "o/r" };
const haceMin = (m) => new Date(Date.now() - m * 60000).toISOString();
const PASO = "Quedan guias para reintentar";

function falso({ mensajes = [], corridas = [], dispatch = 204, pasos = [] }) {
  const llamadas = [];
  const http = async (url, opts = {}) => {
    llamadas.push({ url, metodo: opts.method || "GET" });
    if (url.includes("api.telegram.org")) {
      assert.ok(!url.includes("offset"), "no debe marcar mensajes como leídos");
      return Response.json({ ok: true, result: mensajes });
    }
    if (url.endsWith("/runs?per_page=5")) return Response.json({ workflow_runs: corridas });
    if (url.endsWith("/jobs")) return Response.json({ jobs: [{ steps: pasos }] });
    if (url.endsWith("/dispatches")) return new Response(null, { status: dispatch });
    throw new Error(`URL inesperada ${url}`);
  };
  const telegram = () => llamadas.filter((l) => l.url.includes("api.telegram.org")).length;
  const arranques = () => llamadas.filter((l) => l.url.endsWith("/dispatches")).length;
  return { http, llamadas, telegram, arranques };
}

test("sin mensajes no arranca nada", async () => {
  const f = falso({});
  assert.equal((await revisar(env, f.http)).accion, "nada");
  assert.equal(f.arranques(), 0);
});

test("con mensajes y sin corridas activas arranca el bot", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], corridas: [{ status: "completed", updated_at: haceMin(1) }] });
  assert.equal((await revisar(env, f.http)).accion, "arrancado");
  assert.ok(f.llamadas.some((l) => l.url.endsWith("/dispatches") && l.metodo === "POST"));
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
