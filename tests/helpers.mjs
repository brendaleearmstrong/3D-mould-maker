import pg from 'pg';
import { dbConfig, migrate } from '../db/migrate.mjs';

/** A fresh, fully migrated throwaway database; drop() removes it. */
export async function freshDb() {
  const name = `squishie_test_${process.pid}_${Math.random().toString(36).slice(2, 8)}`;
  const admin = new pg.Client(dbConfig('postgres'));
  await admin.connect();
  await admin.query(`CREATE DATABASE ${name}`);
  await admin.end();
  const pool = new pg.Pool({ ...dbConfig(name), max: 20 });
  const c = await pool.connect();
  await migrate(c, { log: () => {} });
  c.release();
  return {
    name, pool,
    async drop() {
      await pool.end();
      const a = new pg.Client(dbConfig('postgres'));
      await a.connect();
      await a.query(`DROP DATABASE IF EXISTS ${name} WITH (FORCE)`);
      await a.end();
    },
  };
}

export async function seedDesign(pool, nickname = 'Tester') {
  const m = (await pool.query('INSERT INTO makers (nickname) VALUES ($1) RETURNING id', [nickname])).rows[0];
  const d = (await pool.query(`INSERT INTO designs (maker_id, name, source) VALUES ($1, 'Bear', 'built') RETURNING id`, [m.id])).rows[0];
  const r = (await pool.query(`INSERT INTO design_revisions (design_id, revision, spec, engine_version)
    VALUES ($1, 1, '{"pieces":[{"shape":"ball"}]}', 'test') RETURNING id`, [d.id])).rows[0];
  const p = (await pool.query('SELECT id FROM printer_profiles ORDER BY name LIMIT 1')).rows[0];
  return { maker: m.id, design: d.id, revision: r.id, printer: p.id };
}

export const goodParts = (dir = '/tmp/none') => [
  { part: 'top', file_path: `${dir}/top.stl`, bytes: 1000, triangles: 10, volume_mm3: 5, watertight: true, read_back_ok: true },
  { part: 'bottom', file_path: `${dir}/bottom.stl`, bytes: 1000, triangles: 10, volume_mm3: 5, watertight: true, read_back_ok: true },
];
