-- Tablas de la base D1 "guias-cola" del Worker.
-- Se crean una vez con: npx wrangler d1 execute guias-cola --remote --file cola.sql
CREATE TABLE IF NOT EXISTS cola (id INTEGER PRIMARY KEY, cuerpo TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS marca (clave TEXT PRIMARY KEY, valor INTEGER NOT NULL);
