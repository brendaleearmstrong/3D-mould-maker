-- Squishie Lab core entities. Children are known by nickname only.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE makers (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  nickname    text NOT NULL CHECK (length(btrim(nickname)) BETWEEN 1 AND 40),
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE printer_profiles (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  maker_id    uuid REFERENCES makers(id) ON DELETE CASCADE,   -- NULL = shared starter list
  name        text NOT NULL,
  kind        text NOT NULL CHECK (kind IN ('filament', 'resin')),
  bed_x_mm    numeric(6,1) NOT NULL CHECK (bed_x_mm > 0),
  bed_y_mm    numeric(6,1) NOT NULL CHECK (bed_y_mm > 0),
  bed_z_mm    numeric(6,1) NOT NULL CHECK (bed_z_mm > 0),
  from_memory boolean NOT NULL DEFAULT false,                  -- sizes not checked against a manual
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (maker_id, name)
);

CREATE TABLE designs (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  maker_id    uuid NOT NULL REFERENCES makers(id) ON DELETE CASCADE,
  name        text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 60),
  source      text NOT NULL CHECK (source IN ('built', 'drawing', 'surprise')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);

-- Every saved version of a design. A version never changes, so a mould can always be
-- traced back to its exact shape.
CREATE TABLE design_revisions (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  design_id      uuid NOT NULL REFERENCES designs(id) ON DELETE CASCADE,
  revision       integer NOT NULL CHECK (revision >= 1),
  spec           jsonb NOT NULL CHECK (jsonb_typeof(spec -> 'pieces') = 'array'
                                       AND jsonb_array_length(spec -> 'pieces') >= 1),
  engine_version text NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (design_id, revision)
);

CREATE FUNCTION forbid_revision_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'design revisions never change: save a new revision instead';
END $$;
CREATE TRIGGER design_revisions_frozen BEFORE UPDATE ON design_revisions
  FOR EACH ROW EXECUTE FUNCTION forbid_revision_update();

CREATE TABLE mould_jobs (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  revision_id        uuid NOT NULL REFERENCES design_revisions(id) ON DELETE CASCADE,
  printer_profile_id uuid NOT NULL REFERENCES printer_profiles(id) ON DELETE RESTRICT,
  size_mm            numeric(5,1) NOT NULL CHECK (size_mm BETWEEN 10 AND 400),
  settings           jsonb NOT NULL DEFAULT '{}',
  status             text NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued', 'running', 'done', 'failed')),
  attempts           integer NOT NULL DEFAULT 0,
  max_attempts       integer NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
  claimed_by         text,
  claimed_at         timestamptz,
  heartbeat_at       timestamptz,
  error              text,
  facts              jsonb,
  checks             jsonb,
  warnings           jsonb,
  made_in_ms         integer,
  created_at         timestamptz NOT NULL DEFAULT now(),
  finished_at        timestamptz
);
CREATE INDEX mould_jobs_waiting ON mould_jobs (created_at) WHERE status = 'queued';

CREATE TABLE mould_parts (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id       uuid NOT NULL REFERENCES mould_jobs(id) ON DELETE CASCADE,
  part         text NOT NULL CHECK (part IN ('top', 'bottom', 'toy')),
  file_path    text NOT NULL,
  bytes        bigint NOT NULL CHECK (bytes > 84),
  triangles    integer NOT NULL CHECK (triangles > 0),
  volume_mm3   numeric(12,1) NOT NULL CHECK (volume_mm3 > 0),
  watertight   boolean NOT NULL,
  read_back_ok boolean NOT NULL,
  UNIQUE (job_id, part)
);
