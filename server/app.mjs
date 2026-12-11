// Squishie Lab API. Moulds go through the database queue; the engine service does the work.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import express from 'express';
import multer from 'multer';
import pg from 'pg';
import { dbConfig } from '../db/migrate.mjs';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const UUID = /^[0-9a-f-]{36}$/i;

class HttpError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

export function checkSpec(spec) {
  if (!spec || typeof spec !== 'object' || Array.isArray(spec)) throw new HttpError(400, 'spec must be an object');
  if (!Array.isArray(spec.pieces) || spec.pieces.length < 1) throw new HttpError(400, 'a design needs at least one piece');
  if (spec.pieces.length > 40) throw new HttpError(400, 'at most 40 pieces');
  const { size_mm, ...rest } = spec;   // size belongs to the mould job, not the shape
  return rest;
}

export function createApp({ pool, listener, engineVersion = '0.1.0',
                            engineUrl = process.env.ENGINE_URL || 'http://127.0.0.1:7801' }) {
  const ENGINE = engineUrl;
  const app = express();
  app.use(express.json({ limit: '1mb' }));
  // Photos stay in memory and go straight to the engine; they are never written to disk.
  const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 12 * 1024 * 1024, files: 1 } });
  const waiters = new Map();   // job id -> [resolve]
  listener?.on('notification', msg => {
    for (const r of waiters.get(msg.payload) || []) r();
    waiters.delete(msg.payload);
  });

  const wrap = fn => (req, res, next) => Promise.resolve(fn(req, res, next)).catch(next);
  const one = async (sql, args) => (await pool.query(sql, args)).rows[0];
  const id = (v, what) => { if (!UUID.test(String(v || ''))) throw new HttpError(400, `${what} is not a valid id`); return v; };

  app.get('/api/health', wrap(async (req, res) => {
    const db = await one('SELECT count(*)::int AS tables FROM information_schema.tables WHERE table_schema = $1', ['public']);
    let engine = null;
    try { engine = await (await fetch(`${ENGINE}/health`)).json(); } catch { /* engine down */ }
    res.json({ ok: Boolean(engine), db: true, tables: db.tables, engine });
  }));

  app.get('/api/catalog', wrap(async (req, res) => {
    const r = await fetch(`${ENGINE}/catalog`).catch(() => null);
    if (!r?.ok) throw new HttpError(503, 'The mould engine is not running. Start it with npm run dev.');
    res.json(await r.json());
  }));

  app.get('/api/printers', wrap(async (req, res) => {
    const { rows } = await pool.query(`SELECT id, name, kind, bed_x_mm::float AS x, bed_y_mm::float AS y,
      bed_z_mm::float AS z, from_memory FROM printer_profiles WHERE maker_id IS NULL ORDER BY kind, name`);
    res.json(rows);
  }));

  app.post('/api/makers', wrap(async (req, res) => {
    const nickname = String(req.body?.nickname || '').trim();
    if (!nickname || nickname.length > 40) throw new HttpError(400, 'Pick a nickname of 1 to 40 letters.');
    res.status(201).json(await one('INSERT INTO makers (nickname) VALUES ($1) RETURNING id, nickname', [nickname]));
  }));

  app.delete('/api/makers/:id', wrap(async (req, res) => {
    const r = await pool.query('DELETE FROM makers WHERE id = $1', [id(req.params.id, 'maker')]);
    if (!r.rowCount) throw new HttpError(404, 'maker not found');
    res.status(204).end();
  }));

  app.post('/api/designs', wrap(async (req, res) => {
    const { makerId, name, source = 'built', spec } = req.body || {};
    const clean = checkSpec(spec);
    const client = await pool.connect();
    try {
      await client.query('BEGIN');
      const d = (await client.query('INSERT INTO designs (maker_id, name, source) VALUES ($1, $2, $3) RETURNING *',
        [id(makerId, 'maker'), String(name || 'My squishie').slice(0, 60), source])).rows[0];
      const r = (await client.query(`INSERT INTO design_revisions (design_id, revision, spec, engine_version)
        VALUES ($1, 1, $2, $3) RETURNING id, revision`, [d.id, clean, engineVersion])).rows[0];
      await client.query('COMMIT');
      res.status(201).json({ design: d, revision: r });
    } catch (e) { await client.query('ROLLBACK'); throw e; } finally { client.release(); }
  }));

  app.post('/api/designs/:id/revisions', wrap(async (req, res) => {
    const clean = checkSpec(req.body?.spec);
    const designId = id(req.params.id, 'design');
    const r = await one(`INSERT INTO design_revisions (design_id, revision, spec, engine_version)
      SELECT $1, coalesce(max(revision), 0) + 1, $2, $3 FROM design_revisions WHERE design_id = $1
      RETURNING id, revision`, [designId, clean, engineVersion]);
    await pool.query('UPDATE designs SET updated_at = now() WHERE id = $1', [designId]);
    res.status(201).json({ revision: r });
  }));

  async function jobView(jobId) {
    const j = await one(`SELECT id, status, size_mm::float, facts, checks, warnings, error, made_in_ms, attempts
                           FROM mould_jobs WHERE id = $1`, [jobId]);
    if (!j) return null;
    const { rows } = await pool.query(`SELECT part, bytes, triangles, volume_mm3::float, watertight, read_back_ok
                                         FROM mould_parts WHERE job_id = $1 ORDER BY part`, [jobId]);
    j.parts = rows.map(p => ({ ...p, url: `/api/moulds/${jobId}/files/${p.part}.stl` }));
    return j;
  }

  app.post('/api/moulds', wrap(async (req, res) => {
    const { revisionId, printerId, sizeMm } = req.body || {};
    const size = Number(sizeMm);
    if (!(size >= 10 && size <= 400)) throw new HttpError(400, 'Size must be between 10 and 400 mm.');
    const job = await one(`INSERT INTO mould_jobs (revision_id, printer_profile_id, size_mm)
                           VALUES ($1, $2, $3) RETURNING id`, [id(revisionId, 'revision'), id(printerId, 'printer'), size]);
    const finished = new Promise(resolve => {
      const list = waiters.get(job.id) || [];
      list.push(resolve);
      waiters.set(job.id, list);
    });
    // The job may already be finished before we started waiting; check once, then wait.
    const now = await one('SELECT status FROM mould_jobs WHERE id = $1', [job.id]);
    if (now.status === 'queued' || now.status === 'running') {
      await Promise.race([finished, new Promise(r => setTimeout(r, Number(req.query.wait_ms || 30000)))]);
    }
    waiters.delete(job.id);
    res.status(201).json(await jobView(job.id));
  }));

  app.get('/api/moulds/:id', wrap(async (req, res) => {
    const j = await jobView(id(req.params.id, 'mould'));
    if (!j) throw new HttpError(404, 'mould not found');
    res.json(j);
  }));

  app.get('/api/moulds/:id/files/:part.stl', wrap(async (req, res) => {
    const p = await one('SELECT file_path FROM mould_parts WHERE job_id = $1 AND part = $2',
      [id(req.params.id, 'mould'), req.params.part]);
    if (!p || !fs.existsSync(p.file_path)) throw new HttpError(404, 'file not found');
    res.type('model/stl');
    res.attachment(`squishie-${req.params.part}.stl`);
    if (req.query.inline) res.set('Content-Disposition', 'inline');
    fs.createReadStream(p.file_path).pipe(res);
  }));

  app.post('/api/drawings', upload.single('photo'), wrap(async (req, res) => {
    if (!req.file) throw new HttpError(400, 'Choose a photo of a drawing.');
    const r = await fetch(`${ENGINE}/drawing`, { method: 'POST', body: req.file.buffer,
      headers: { 'Content-Type': 'application/octet-stream' } }).catch(() => null);
    req.file.buffer = null;
    if (!r) throw new HttpError(503, 'The mould engine is not running.');
    const body = await r.json();
    if (!r.ok) throw new HttpError(r.status, body.error || 'drawing failed');
    res.json(body);
  }));

  app.get('/api/overview', wrap(async (req, res) => {
    const { rows } = await pool.query('SELECT * FROM mould_overview ORDER BY created_at DESC LIMIT 20');
    res.json(rows);
  }));

  const dist = path.join(ROOT, 'web', 'dist');
  if (fs.existsSync(dist)) {
    app.use(express.static(dist));
    app.get(/^\/(?!api\/).*/, (req, res) => res.sendFile(path.join(dist, 'index.html')));
  }

  app.use((err, req, res, next) => { // eslint-disable-line no-unused-vars
    if (err instanceof HttpError) return res.status(err.status).json({ error: err.message });
    if (err?.code === 'LIMIT_FILE_SIZE') return res.status(413).json({ error: 'The photo must be smaller than 12 MB.' });
    if (err?.code === '23503') return res.status(404).json({ error: 'That maker, design, revision or printer does not exist.' });
    if (err?.code === '23514' || err?.code === '22P02') return res.status(400).json({ error: err.message });
    console.error(err);
    res.status(500).json({ error: 'Something went wrong on our side.' });
  });
  return app;
}

export async function connect() {
  const pool = new pg.Pool(dbConfig());
  const listener = new pg.Client(dbConfig());
  await listener.connect();
  await listener.query('LISTEN mould_done');
  return { pool, listener };
}
