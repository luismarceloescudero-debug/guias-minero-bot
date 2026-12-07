-- Tablas de la base D1 "guias-cola" del Worker.
-- Se crean una vez con: npx wrangler d1 execute guias-cola --remote --file cola.sql
CREATE TABLE IF NOT EXISTS cola (id INTEGER PRIMARY KEY, cuerpo TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS marca (clave TEXT PRIMARY KEY, valor INTEGER NOT NULL);
-- Estado del bot (choferes, canteras, pedidos): fuera del repo, que es público.
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, json TEXT NOT NULL, actualizado INTEGER NOT NULL);
