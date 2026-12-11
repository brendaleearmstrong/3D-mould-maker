import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { freshDb, goodParts, seedDesign } from './helpers.mjs';

let db, pool;
beforeAll(async () => { db = await freshDb(); pool = db.pool; });
afterAll(async () => { await db?.drop(); });

const q = (sql, args) => pool.query(sql, args);
const job = async (s, size = 60) => (await q(`INSERT INTO mould_jobs (revision_id, printer_profile_id, size_mm)
  VALUES ($1, $2, $3) RETURNING id`, [s.revision, s.printer, size])).rows[0].id;

describe('tables and rules', () => {
  it('has every table, the overview and 15 starter printers', async () => {
    const t = (await q(`SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY 1`)).rows.map(r => r.table_name);
    expect(t).toEqual(['design_revisions', 'designs', 'file_deletions', 'makers', 'mould_jobs', 'mould_overview',
      'mould_parts', 'printer_profiles', 'schema_migrations']);
    expect((await q('SELECT count(*)::int AS n FROM printer_profiles')).rows[0].n).toBe(15);
  });

  it('refuses a blank nickname', async () => {
    await expect(q(`INSERT INTO makers (nickname) VALUES ('   ')`)).rejects.toThrow(/check/);
  });

  it('refuses a design with no pieces', async () => {
    const s = await seedDesign(pool);
    await expect(q(`INSERT INTO design_revisions (design_id, revision, spec, engine_version)
      VALUES ($1, 2, '{"pieces":[]}', 't')`, [s.design])).rejects.toThrow(/check/);
  });

  it('never changes a saved revision', async () => {
    const s = await seedDesign(pool);
    await expect(q(`UPDATE design_revisions SET spec = '{"pieces":[{"shape":"egg"}]}' WHERE id = $1`, [s.revision]))
      .rejects.toThrow(/never change/);
  });

  it('refuses a mould job without a size', async () => {
    const s = await seedDesign(pool);
    await expect(q('INSERT INTO mould_jobs (revision_id, printer_profile_id) VALUES ($1, $2)', [s.revision, s.printer]))
      .rejects.toThrow(/null/);
  });
});

describe('job queue', () => {
  it('cannot mark a job done without two watertight halves', async () => {
    const s = await seedDesign(pool);
    const id = await job(s);
    await expect(q(`UPDATE mould_jobs SET status = 'done' WHERE id = $1`, [id])).rejects.toThrow(/two watertight halves/);
    await q(`SELECT * FROM claim_job('w1')`);
    const leaky = goodParts(); leaky[1].watertight = false;
    await expect(q(`SELECT complete_job($1, 'w1', '{}', '{}', '[]', 10, $2)`, [id, JSON.stringify(leaky)]))
      .rejects.toThrow(/two watertight halves/);
    // nothing was saved by the failed attempt
    expect((await q('SELECT count(*)::int AS n FROM mould_parts WHERE job_id = $1', [id])).rows[0].n).toBe(0);
    await q(`SELECT complete_job($1, 'w1', '{}', '{}', '[]', 10, $2)`, [id, JSON.stringify(goodParts())]);
    expect((await q('SELECT status FROM mould_jobs WHERE id = $1', [id])).rows[0].status).toBe('done');
  });

  it('twelve engines empty a queue of 200 jobs, each job done exactly once', async () => {
    await q(`DELETE FROM mould_jobs`);
    const s = await seedDesign(pool);
    for (let i = 0; i < 200; i++) await job(s);
    const doneBy = new Map();
    const engine = async name => {
      const c = await pool.connect();
      try {
        for (;;) {
          const r = (await c.query('SELECT * FROM claim_job($1)', [name])).rows[0];
          if (!r) return;
          await c.query(`SELECT complete_job($1, $2, '{}', '{}', '[]', 1, $3)`, [r.id, name, JSON.stringify(goodParts(`/tmp/${r.id}`))]);
          expect(doneBy.has(r.id)).toBe(false);
          doneBy.set(r.id, name);
        }
      } finally { c.release(); }
    };
    await Promise.all(Array.from({ length: 12 }, (_, i) => engine(`e${i}`)));
    expect(doneBy.size).toBe(200);
    expect(new Set(doneBy.values()).size).toBeGreaterThan(1);
    expect((await q(`SELECT count(*)::int AS n FROM mould_jobs WHERE status = 'done'`)).rows[0].n).toBe(200);
  });

  it('gives a crashed engine’s job to another, and fails it after three tries', async () => {
    await q(`DELETE FROM mould_jobs`);
    const s = await seedDesign(pool);
    const id = await job(s);
    for (let attempt = 1; attempt <= 3; attempt++) {
      const r = (await q(`SELECT * FROM claim_job($1, interval '0 seconds')`, [`crashy${attempt}`])).rows[0];
      expect(r.id).toBe(id);
      expect(r.attempts).toBe(attempt);
      await q(`UPDATE mould_jobs SET heartbeat_at = now() - interval '1 hour' WHERE id = $1`, [id]);
    }
    const none = (await q(`SELECT * FROM claim_job('next', interval '1 minute')`)).rows;
    expect(none).toHaveLength(0);
    const j = (await q('SELECT status, error FROM mould_jobs WHERE id = $1', [id])).rows[0];
    expect(j.status).toBe('failed');
    expect(j.error).toMatch(/stopped responding/);
  });

  it('a too-big design fails at once, without retries', async () => {
    const s = await seedDesign(pool);
    const id = await job(s, 300);
    await q(`SELECT * FROM claim_job('w')`);
    await q(`SELECT fail_job($1, 'w', 'Too big for this printer.', false)`, [id]);
    expect((await q('SELECT status FROM mould_jobs WHERE id = $1', [id])).rows[0].status).toBe('failed');
  });
});

describe('deleting a child’s work', () => {
  it('removes everything of theirs and lists their mould files for deletion', async () => {
    await q(`DELETE FROM mould_jobs`);
    const s = await seedDesign(pool, 'Leaving');
    const id = await job(s);
    await q(`SELECT * FROM claim_job('w')`);
    await q(`SELECT complete_job($1, 'w', '{}', '{}', '[]', 1, $2)`, [id, JSON.stringify(goodParts('/tmp/leaving'))]);
    await q('DELETE FROM makers WHERE id = $1', [s.maker]);
    const left = async (sql, arg) => (await q(sql, [arg])).rows[0].n;
    expect(await left('SELECT count(*)::int AS n FROM designs WHERE id = $1', s.design)).toBe(0);
    expect(await left('SELECT count(*)::int AS n FROM design_revisions WHERE id = $1', s.revision)).toBe(0);
    expect(await left('SELECT count(*)::int AS n FROM mould_jobs WHERE id = $1', id)).toBe(0);
    expect(await left('SELECT count(*)::int AS n FROM mould_parts WHERE job_id = $1', id)).toBe(0);
    const files = (await q(`SELECT path FROM file_deletions WHERE path LIKE '/tmp/leaving/%' ORDER BY path`)).rows.map(r => r.path);
    expect(files).toEqual(['/tmp/leaving/bottom.stl', '/tmp/leaving/top.stl']);
  });

  it('shows mould jobs in plain words', async () => {
    const s = await seedDesign(pool, 'Ada');
    await job(s, 45);
    const row = (await q('SELECT maker, design, size_mm::float, status, watertight_halves::int FROM mould_overview WHERE maker = $1', ['Ada'])).rows[0];
    expect(row).toMatchObject({ maker: 'Ada', design: 'Bear', size_mm: 45, status: 'queued', watertight_halves: 0 });
  });
});
