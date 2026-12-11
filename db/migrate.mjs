// Applies db/migrations/*.sql in order, each in its own transaction, once.
// node db/migrate.mjs            apply new migrations
// node db/migrate.mjs --status   list migrations and whether they are applied
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';

const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), 'migrations');

export function dbConfig(database = process.env.PGDATABASE || 'squishie_lab') {
  return { host: process.env.PGHOST || '/tmp', port: Number(process.env.PGPORT || 5432), database,
           user: process.env.PGUSER || process.env.USER || 'root' };
}

export async function migrate(client, { log = console.log } = {}) {
  await client.query(`CREATE TABLE IF NOT EXISTS schema_migrations (
    filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())`);
  const done = new Set((await client.query('SELECT filename FROM schema_migrations')).rows.map(r => r.filename));
  const files = fs.readdirSync(dir).filter(f => f.endsWith('.sql')).sort();
  const applied = [];
  for (const f of files) {
    if (done.has(f)) continue;
    const sql = fs.readFileSync(path.join(dir, f), 'utf8');
    await client.query('BEGIN');
    try {
      await client.query(sql);
      await client.query('INSERT INTO schema_migrations (filename) VALUES ($1)', [f]);
      await client.query('COMMIT');
      applied.push(f);
      log(`applied ${f}`);
    } catch (e) {
      await client.query('ROLLBACK');
      throw new Error(`${f}: ${e.message}`);
    }
  }
  return { files, applied };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const client = new pg.Client(dbConfig());
  await client.connect();
  try {
    if (process.argv.includes('--status')) {
      await client.query(`CREATE TABLE IF NOT EXISTS schema_migrations (
        filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())`);
      const done = new Map((await client.query('SELECT filename, applied_at FROM schema_migrations')).rows
        .map(r => [r.filename, r.applied_at]));
      for (const f of fs.readdirSync(dir).filter(f => f.endsWith('.sql')).sort()) {
        console.log(`${done.has(f) ? 'applied ' : 'PENDING '} ${f}`);
      }
    } else {
      const { applied } = await migrate(client);
      if (!applied.length) console.log('database is up to date');
    }
  } finally {
    await client.end();
  }
}
