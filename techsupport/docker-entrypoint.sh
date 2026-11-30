#!/bin/sh
# Prepara o banco e sobe o servidor (que tambem serve o front).
set -e

mkdir -p /data/uploads /data/whatsapp-auth /data/whatsapp-session

# 1) cria o banco "techsupport" no Postgres do Hub, se ainda nao existir
node ensure-db.mjs

# 2) banco vazio: cria as tabelas pelo shared/schema.ts (o server/migration.ts
#    so ajusta um banco que ja existe). Banco com dados (restaurado do
#    Replit) nao e tocado.
if ! node -e '
  const { Client } = require("pg");
  const c = new Client({ connectionString: process.env.DATABASE_URL });
  c.connect()
    .then(() => c.query("select to_regclass($$public.tickets$$) as t"))
    .then(r => { c.end(); process.exit(r.rows[0].t ? 0 : 1); })
    .catch(e => { console.error(e.message); process.exit(2); });
'; then
  echo "Banco vazio: criando as tabelas (drizzle-kit push)"
  timeout 180 npx drizzle-kit push --force </dev/null \
    || echo "AVISO: drizzle-kit push nao concluiu - confira o schema do banco"
fi

exec node dist/index.js
