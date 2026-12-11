-- Job queue, safe saving of finished moulds, and cleanup of files on disk.

-- Files on disk whose rows were deleted (for example when a child's work is deleted).
-- The engine removes them and marks them done, so a crash can't leave them forgotten.
CREATE TABLE file_deletions (
  id         bigserial PRIMARY KEY,
  path       text NOT NULL,
  queued_at  timestamptz NOT NULL DEFAULT now(),
  done_at    timestamptz
);

CREATE FUNCTION queue_part_file_deletion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO file_deletions (path) VALUES (OLD.file_path);
  RETURN OLD;
END $$;
CREATE TRIGGER mould_parts_file_cleanup AFTER DELETE ON mould_parts
  FOR EACH ROW EXECUTE FUNCTION queue_part_file_deletion();

-- A job can only be marked done with a top and a bottom half that are both watertight
-- and were read back from disk successfully. Checked at commit time.
CREATE FUNCTION check_job_done() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE good integer;
BEGIN
  IF NEW.status = 'done' THEN
    SELECT count(*) INTO good FROM mould_parts
     WHERE job_id = NEW.id AND part IN ('top', 'bottom') AND watertight AND read_back_ok;
    IF good <> 2 THEN
      RAISE EXCEPTION 'mould job % cannot be done without two watertight halves (has %)', NEW.id, good;
    END IF;
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER mould_jobs_done_needs_halves
  AFTER INSERT OR UPDATE OF status ON mould_jobs
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION check_job_done();

-- Take the oldest waiting job. Several engines can call this at once and never get the
-- same job (SKIP LOCKED). A job whose engine stopped sending heartbeats for 2 minutes
-- goes back in the queue; after max_attempts it is marked failed so it can't block others.
CREATE FUNCTION claim_job(worker text, stale interval DEFAULT interval '2 minutes')
RETURNS SETOF mould_jobs LANGUAGE plpgsql AS $$
BEGIN
  UPDATE mould_jobs SET status = 'failed', finished_at = now(),
         error = coalesce(error, 'engine stopped responding ' || attempts || ' times')
   WHERE status = 'running' AND heartbeat_at < now() - stale AND attempts >= max_attempts;
  UPDATE mould_jobs SET status = 'queued', claimed_by = NULL
   WHERE status = 'running' AND heartbeat_at < now() - stale AND attempts < max_attempts;

  RETURN QUERY
  UPDATE mould_jobs j SET status = 'running', attempts = j.attempts + 1, claimed_by = worker,
         claimed_at = now(), heartbeat_at = now()
   WHERE j.id = (SELECT id FROM mould_jobs WHERE status = 'queued'
                  ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
  RETURNING j.*;
END $$;

CREATE FUNCTION heartbeat(job uuid, worker text) RETURNS boolean LANGUAGE sql AS $$
  UPDATE mould_jobs SET heartbeat_at = now()
   WHERE id = job AND claimed_by = worker AND status = 'running'
  RETURNING true;
$$;

-- Save a finished mould: parts and status in one transaction, or nothing at all.
-- parts: [{"part":"top","file_path":..,"bytes":..,"triangles":..,"volume_mm3":..,
--          "watertight":true,"read_back_ok":true}, ...]
CREATE FUNCTION complete_job(job uuid, worker text, p_facts jsonb, p_checks jsonb,
                             p_warnings jsonb, p_ms integer, parts jsonb)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  PERFORM 1 FROM mould_jobs WHERE id = job AND claimed_by = worker AND status = 'running' FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'job % is not running for worker %', job, worker;
  END IF;
  INSERT INTO mould_parts (job_id, part, file_path, bytes, triangles, volume_mm3, watertight, read_back_ok)
  SELECT job, p->>'part', p->>'file_path', (p->>'bytes')::bigint, (p->>'triangles')::int,
         (p->>'volume_mm3')::numeric, (p->>'watertight')::boolean, (p->>'read_back_ok')::boolean
    FROM jsonb_array_elements(parts) p;
  UPDATE mould_jobs SET status = 'done', facts = p_facts, checks = p_checks, warnings = p_warnings,
         made_in_ms = p_ms, finished_at = now(), error = NULL
   WHERE id = job;
  PERFORM pg_notify('mould_done', job::text);
END $$;

CREATE FUNCTION fail_job(job uuid, worker text, reason text, retry boolean DEFAULT false)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  UPDATE mould_jobs
     SET status = CASE WHEN retry AND attempts < max_attempts THEN 'queued' ELSE 'failed' END,
         error = reason, claimed_by = NULL,
         finished_at = CASE WHEN retry AND attempts < max_attempts THEN NULL ELSE now() END
   WHERE id = job AND claimed_by = worker AND status = 'running';
  PERFORM pg_notify('mould_done', job::text);
END $$;

-- Wake engines as soon as a job is queued.
CREATE FUNCTION notify_job_queued() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_notify('mould_queued', NEW.id::text);
  RETURN NEW;
END $$;
CREATE TRIGGER mould_jobs_notify AFTER INSERT ON mould_jobs
  FOR EACH ROW EXECUTE FUNCTION notify_job_queued();

-- One place to see every mould job in plain words.
CREATE VIEW mould_overview AS
SELECT j.id, j.created_at, d.name AS design, m.nickname AS maker, r.revision,
       p.name AS printer, j.size_mm, j.status, j.attempts, j.made_in_ms,
       (j.facts ->> 'fill_ml')::numeric AS fill_ml,
       (SELECT count(*) FROM mould_parts mp WHERE mp.job_id = j.id AND mp.part IN ('top','bottom')
          AND mp.watertight AND mp.read_back_ok) AS watertight_halves,
       j.error
  FROM mould_jobs j
  JOIN design_revisions r ON r.id = j.revision_id
  JOIN designs d ON d.id = r.design_id
  JOIN makers m ON m.id = d.maker_id
  JOIN printer_profiles p ON p.id = j.printer_profile_id;
