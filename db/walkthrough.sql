-- Walkthrough: from a maker to a finished mould, showing the rules at work.
-- Run: psql -h /tmp -d squishie_lab -f db/walkthrough.sql
-- Everything happens inside one transaction and is undone at the end.
\set ON_ERROR_STOP off
BEGIN;

INSERT INTO makers (nickname) VALUES ('Walkthrough') RETURNING id AS maker \gset
INSERT INTO designs (maker_id, name, source) VALUES (:'maker', 'Bun', 'built') RETURNING id AS design \gset
INSERT INTO design_revisions (design_id, revision, spec, engine_version)
  VALUES (:'design', 1, '{"pieces":[{"shape":"ball","size":0.8}]}', '0.1.0') RETURNING id AS rev \gset
SELECT id AS printer FROM printer_profiles WHERE name = 'Bambu Lab A1 mini' \gset

\echo '--- 1. A saved revision never changes (expect an error):'
SAVEPOINT s1;
UPDATE design_revisions SET spec = '{"pieces":[{"shape":"egg"}]}' WHERE id = :'rev';
ROLLBACK TO s1;

\echo '--- 2. Queue a mould job, and an engine claims it:'
INSERT INTO mould_jobs (revision_id, printer_profile_id, size_mm) VALUES (:'rev', :'printer', 60) RETURNING id AS job \gset
SELECT id = :'job' AS claimed_ours, status, attempts FROM claim_job('walkthrough-engine');

\echo '--- 3. Marking it done with a leaky half is refused (expect an error):'
SAVEPOINT s2;
SELECT complete_job(:'job', 'walkthrough-engine', '{}', '{}', '[]', 300,
  '[{"part":"top","file_path":"/tmp/w/top.stl","bytes":900,"triangles":9,"volume_mm3":5,"watertight":true,"read_back_ok":true},
    {"part":"bottom","file_path":"/tmp/w/bottom.stl","bytes":900,"triangles":9,"volume_mm3":5,"watertight":false,"read_back_ok":true}]');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK TO s2;

\echo '--- 4. With two watertight halves it is saved:'
SELECT complete_job(:'job', 'walkthrough-engine', '{"fill_ml": 12.3}', '{}', '[]', 300,
  '[{"part":"top","file_path":"/tmp/w/top.stl","bytes":900,"triangles":9,"volume_mm3":5,"watertight":true,"read_back_ok":true},
    {"part":"bottom","file_path":"/tmp/w/bottom.stl","bytes":900,"triangles":9,"volume_mm3":5,"watertight":true,"read_back_ok":true}]');
SET CONSTRAINTS ALL IMMEDIATE;
SELECT design, maker, size_mm, status, fill_ml, watertight_halves FROM mould_overview WHERE id = :'job';

\echo '--- 5. Deleting the maker deletes their work and lists their files for deletion:'
DELETE FROM makers WHERE id = :'maker';
SELECT (SELECT count(*) FROM designs WHERE id = :'design') AS designs_left,
       (SELECT count(*) FROM file_deletions WHERE path LIKE '/tmp/w/%') AS files_to_delete;

ROLLBACK;
\echo '--- Done. Everything above was undone.'
