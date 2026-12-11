# Squishie Lab

Kids design squishies by combining, stretching, squishing and merging shapes, or by uploading a photo of a drawing. The engine turns each design into a **watertight two-part mould** (top and bottom halves as STL files) with one-way pins, a pour funnel and air vents, ready for a 3D printer.

Everything runs locally: React + TypeScript + Three.js + Vite (lab), Node + Express (API), PostgreSQL (`squishie_lab`), Python (engine: NumPy, SciPy, scikit-image, Shapely, Manifold, OpenCV, Numba, trimesh), Vitest, pytest and Playwright.

## Run it

```bash
npm run setup     # first time only: packages + database migrations
npm run dev       # engine service + API + lab at http://localhost:5173
npm run doctor    # checks every part and says what to fix
```

PostgreSQL is expected on the socket in `/tmp` (set `PGHOST`, `PGPORT`, `PGUSER` to change).

## Manual tests

```bash
npm run test:py       # engine: 93 tests, about 20 s
npm run test:node     # database and API: 20 tests, on a throwaway database
npm run test:e2e      # browser: build, resize, drawing upload, download, local-only (uses installed Chrome)
npm run toys          # example squishies + moulds in moulds/examples
npm run bench:quick   # 100 seeded designs
npm run bench         # all 10,000 (about 35-40 min on 2 cores)
npm run look -- moulds/examples/bear-top.stl
psql -h /tmp -d squishie_lab -f db/walkthrough.sql   # the database rules, step by step (undone at the end)
```

```sql
-- psql -h /tmp -d squishie_lab
\dt
SELECT name, kind, bed_x_mm, bed_y_mm, bed_z_mm, from_memory FROM printer_profiles ORDER BY kind, name;
SELECT design, maker, size_mm, status, made_in_ms, fill_ml, watertight_halves, error
  FROM mould_overview ORDER BY created_at DESC LIMIT 10;
SELECT status, count(*) FROM mould_jobs GROUP BY status;
SELECT * FROM claim_job('me');   -- no rows when nothing is waiting
```

## Try it

Open http://localhost:5173. Press **Upload a drawing** and pick `examples/example-cat.jpg` (a photo of a marker drawing on a table, with uneven light and a gap in the outline), or press **Surprise me**. Change the size or any slider and the mould remakes itself. Choose **Mould** and slide it open. Double-click the squishie to squish it.

## Good to know

- Nothing has been printed on a real printer yet. Print a small one first.
- The 15 starter printer sizes are from memory and marked as such in the database; check yours against its manual.
- Some designs can't come out of a two-part mould as drawn (an overhang, a ring standing up). The engine first turns the toy to need as little change as possible, then fills what would lock it in, and tells the child how much it filled.
- Photos of drawings are never written to disk; only the outline and lines are kept, as coordinates.

See `docs/architecture.md` for how it works and `schema.md` for the database.
