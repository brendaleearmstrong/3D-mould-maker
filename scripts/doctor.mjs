// Checks every part of the lab and says what to fix.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import pg from 'pg';
import { dbConfig } from '../db/migrate.mjs';

const rows = [];
const ok = (name, good, detail) => rows.push([good ? 'ok  ' : 'FIX ', name, detail]);

ok('Node', Number(process.versions.node.split('.')[0]) >= 20, process.versions.node);
const py = spawnSync('python3', ['-c', `
import sys, importlib.util
mods = ["numpy","scipy","skimage","cv2","shapely","manifold3d","trimesh","numba","psycopg","pytest"]
bad = [m for m in mods if importlib.util.find_spec(m) is None]
print(sys.version.split()[0], "missing: " + ",".join(bad) if bad else "all engine libraries present")`], { encoding: 'utf8' });
ok('Python + engine libraries', py.status === 0 && !py.stdout.includes('missing'), py.stdout.trim() || py.stderr.trim());
try {
  const c = new pg.Client(dbConfig());
  await c.connect();
  const t = (await c.query(`SELECT count(*)::int AS n FROM information_schema.tables WHERE table_schema = 'public'`)).rows[0].n;
  const m = (await c.query(`SELECT count(*)::int AS n FROM schema_migrations`)).rows[0].n;
  const files = fs.readdirSync('db/migrations').filter(f => f.endsWith('.sql')).length;
  ok('PostgreSQL squishie_lab', true, `${t} tables and views`);
  ok('Migrations', m === files, `${m} of ${files} applied${m === files ? '' : ' — run npm run db:migrate'}`);
  await c.end();
} catch (e) {
  ok('PostgreSQL squishie_lab', false, e.message);
}
try {
  const h = await (await fetch('http://127.0.0.1:7801/health')).json();
  ok('Engine service', h.ok, `version ${h.engine_version}`);
} catch { ok('Engine service', false, 'not running — npm run dev'); }
try {
  const h = await (await fetch('http://localhost:5173/api/health')).json();
  ok('Lab and API', h.db, 'http://localhost:5173');
} catch { ok('Lab and API', false, 'not running — npm run dev'); }
ok('Lab screens built', fs.existsSync('web/dist/index.html'), fs.existsSync('web/dist/index.html') ? 'web/dist' : 'npm run web:build');
const chrome = ['/usr/bin/google-chrome', '/usr/bin/chromium'].find(p => fs.existsSync(p));
ok('Browser for tests', Boolean(chrome), chrome || 'no Chrome found');

for (const [s, n, d] of rows) console.log(`${s} ${n.padEnd(26)} ${d}`);
process.exit(rows.some(r => r[0].startsWith('FIX')) ? 1 : 0);
