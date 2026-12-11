// API tests against a throwaway database. A small stand-in engine answers the queue,
// so these tests check the API's own behaviour; the real engine has its own tests.
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import pg from 'pg';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { dbConfig } from '../db/migrate.mjs';
import { freshDb } from './helpers.mjs';

let db, server, base, fakeEngine, listener, stop = false;
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'squishie-api-'));

beforeAll(async () => {
  db = await freshDb();
  // stand-in engine HTTP (catalog + drawing)
  fakeEngine = http.createServer((req, res) => {
    let n = 0;
    req.on('data', c => { n += c.length; });
    req.on('end', () => {
      res.setHeader('Content-Type', 'application/json');
      if (req.url === '/catalog') return res.end(JSON.stringify({ shapes: [{ id: 'ball', label: 'Ball' }], textures: {} }));
      if (req.url === '/health') return res.end(JSON.stringify({ ok: true }));
      if (req.url === '/drawing') return res.end(JSON.stringify({ piece: { shape: 'drawing', bytes_seen: n } }));
      res.statusCode = 404; res.end('{}');
    });
  }).listen(0);
  const engineUrl = `http://127.0.0.1:${fakeEngine.address().port}`;
  // stand-in engine worker: completes queued jobs; sizes over 200 mm are "too big"
  const worker = new pg.Client(dbConfig(db.name));
  await worker.connect();
  (async () => {
    while (!stop) {
      const j = (await worker.query(`SELECT * FROM claim_job('fake')`)).rows[0];
      if (!j) { await new Promise(r => setTimeout(r, 20)); continue; }
      if (Number(j.size_mm) > 200) {
        await worker.query(`SELECT fail_job($1, 'fake', 'Too big for this printer. The largest size that fits is 145 mm.', false)`, [j.id]);
        continue;
      }
      const parts = ['top', 'bottom', 'toy'].map(p => {
        const f = path.join(dir, `${j.id}-${p}.stl`);
        fs.writeFileSync(f, Buffer.alloc(184));
        return { part: p, file_path: f, bytes: 184, triangles: 2, volume_mm3: 1, watertight: true, read_back_ok: true };
      });
      await worker.query(`SELECT complete_job($1, 'fake', $2, '{"volume":{"ok":true}}', '[]', 5, $3)`,
        [j.id, JSON.stringify({ size_mm: Number(j.size_mm) }), JSON.stringify(parts)]);
    }
    await worker.end();
  })();
  listener = new pg.Client(dbConfig(db.name));
  await listener.connect();
  await listener.query('LISTEN mould_done');
  const { createApp } = await import('../server/app.mjs');
  server = createApp({ pool: db.pool, listener, engineUrl }).listen(0);
  base = `http://127.0.0.1:${server.address().port}`;
});

afterAll(async () => {
  stop = true;
  await new Promise(r => setTimeout(r, 100));
  server?.close(); fakeEngine?.close();
  await listener?.end();
  await db?.drop();
});

const post = (u, body) => fetch(base + u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

describe('API', () => {
  let maker, design, revision, printer;

  it('reports health and lists printers', async () => {
    const h = await (await fetch(`${base}/api/health`)).json();
    expect(h.db).toBe(true);
    const p = await (await fetch(`${base}/api/printers`)).json();
    expect(p).toHaveLength(15);
    printer = p.find(x => x.name === 'Bambu Lab A1 mini').id;
  });

  it('makes a maker, refusing a blank nickname', async () => {
    expect((await post('/api/makers', { nickname: ' ' })).status).toBe(400);
    const r = await post('/api/makers', { nickname: 'Pip' });
    expect(r.status).toBe(201);
    maker = (await r.json()).id;
  });

  it('saves a design and new revisions, never changing old ones', async () => {
    expect((await post('/api/designs', { makerId: maker, spec: { pieces: [] } })).status).toBe(400);
    const r = await (await post('/api/designs', { makerId: maker, name: 'Bun', spec: { pieces: [{ shape: 'ball' }], size_mm: 99 } })).json();
    design = r.design.id; revision = r.revision.id;
    expect(r.revision.revision).toBe(1);
    const r2 = await (await post(`/api/designs/${design}/revisions`, { spec: { pieces: [{ shape: 'egg' }] } })).json();
    expect(r2.revision.revision).toBe(2);
    const spec = (await db.pool.query('SELECT spec FROM design_revisions WHERE id = $1', [revision])).rows[0].spec;
    expect(spec).toEqual({ pieces: [{ shape: 'ball' }] });   // size is the mould's business, not the shape's
  });

  it('makes a mould through the queue and serves its files', async () => {
    const j = await (await post('/api/moulds', { revisionId: revision, printerId: printer, sizeMm: 60 })).json();
    expect(j.status).toBe('done');
    expect(j.parts.map(p => p.part)).toEqual(['bottom', 'top', 'toy']);
    const f = await fetch(base + j.parts[1].url);
    expect(f.status).toBe(200);
    expect(f.headers.get('content-type')).toMatch(/stl/);
    expect((await f.arrayBuffer()).byteLength).toBe(184);
  });

  it('a new size makes a new mould with that size', async () => {
    const a = await (await post('/api/moulds', { revisionId: revision, printerId: printer, sizeMm: 45 })).json();
    const b = await (await post('/api/moulds', { revisionId: revision, printerId: printer, sizeMm: 90 })).json();
    expect([a.size_mm, b.size_mm]).toEqual([45, 90]);
    expect(a.id).not.toBe(b.id);
  });

  it('says plainly when a mould is too big', async () => {
    const j = await (await post('/api/moulds', { revisionId: revision, printerId: printer, sizeMm: 300 })).json();
    expect(j.status).toBe('failed');
    expect(j.error).toMatch(/largest size that fits/);
  });

  it('refuses nonsense ids and sizes', async () => {
    expect((await post('/api/moulds', { revisionId: 'x', printerId: printer, sizeMm: 60 })).status).toBe(400);
    expect((await post('/api/moulds', { revisionId: revision, printerId: printer, sizeMm: 5 })).status).toBe(400);
    expect((await post('/api/moulds', { revisionId: printer, printerId: printer, sizeMm: 60 })).status).toBe(404);
  });

  it('passes a drawing photo to the engine without storing it', async () => {
    const fd = new FormData();
    fd.append('photo', new Blob([Buffer.alloc(5000, 1)], { type: 'image/jpeg' }), 'cat.jpg');
    const r = await (await fetch(`${base}/api/drawings`, { method: 'POST', body: fd })).json();
    expect(r.piece.bytes_seen).toBe(5000);
    const filesNow = fs.readdirSync(dir).filter(f => !f.endsWith('.stl'));
    expect(filesNow).toEqual([]);
  });

  it('deleting a maker removes their work', async () => {
    const r = await fetch(`${base}/api/makers/${maker}`, { method: 'DELETE' });
    expect(r.status).toBe(204);
    expect((await db.pool.query('SELECT count(*)::int AS n FROM designs')).rows[0].n).toBe(0);
    expect((await db.pool.query('SELECT count(*)::int AS n FROM file_deletions')).rows[0].n).toBeGreaterThanOrEqual(6);
  });
});
