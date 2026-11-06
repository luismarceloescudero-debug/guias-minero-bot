// node --test cloudflare/worker.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { revisar } from "./worker.js";

const env = { TELEGRAM_TOKEN: "t", GITHUB_TOKEN: "g", REPO: "o/r" };

function falso({ mensajes = [], corridas = [], dispatch = 204 }) {
  const llamadas = [];
  const http = async (url, opts = {}) => {
    llamadas.push({ url, metodo: opts.method || "GET" });
    if (url.includes("api.telegram.org")) {
      assert.ok(!url.includes("offset"), "no debe marcar mensajes como leídos");
      return Response.json({ ok: true, result: mensajes });
    }
    if (url.endsWith("/runs?per_page=5")) return Response.json({ workflow_runs: corridas });
    if (url.endsWith("/dispatches")) return new Response(null, { status: dispatch });
    throw new Error(`URL inesperada ${url}`);
  };
  return { http, llamadas };
}

test("sin mensajes no arranca nada", async () => {
  const f = falso({});
  assert.equal((await revisar(env, f.http)).accion, "nada");
  assert.equal(f.llamadas.length, 1);
});

test("con mensajes y sin corridas activas arranca el bot", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], corridas: [{ status: "completed" }] });
  assert.equal((await revisar(env, f.http)).accion, "arrancado");
  assert.ok(f.llamadas.some((l) => l.url.endsWith("/dispatches") && l.metodo === "POST"));
});

test("con una corrida en marcha no arranca otra", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], corridas: [{ status: "in_progress" }] });
  assert.equal((await revisar(env, f.http)).accion, "esperar");
  assert.ok(!f.llamadas.some((l) => l.url.endsWith("/dispatches")));
});

test("si GitHub rechaza el arranque lo informa", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], dispatch: 403 });
  assert.equal((await revisar(env, f.http)).accion, "error");
});

test("mirar sin arrancar (la URL publica) nunca dispara el workflow", async () => {
  const f = falso({ mensajes: [{ update_id: 1 }], corridas: [{ status: "completed" }] });
  assert.equal((await revisar(env, f.http, false)).accion, "arrancaria");
  assert.ok(!f.llamadas.some((l) => l.url.endsWith("/dispatches")));
});
