# Squishie Lab database (`squishie_lab`)

**Built:** 7 tables, 1 view, and the migration log (`schema_migrations`). **Planned:** the rest of the map below, to be added one step at a time with the Lead's approval.

```mermaid
erDiagram
    makers ||--o{ designs : "makes"
    makers ||--o{ printer_profiles : "owns (own printers)"
    designs ||--|{ design_revisions : "saved as"
    design_revisions ||--o{ mould_jobs : "moulded by"
    printer_profiles ||--o{ mould_jobs : "for"
    mould_jobs ||--o{ mould_parts : "produces"
    mould_parts ||..o{ file_deletions : "file queued on delete"

    makers {
        uuid id PK
        text nickname "1-40 chars, no personal details"
        timestamptz created_at
    }
    printer_profiles {
        uuid id PK
        uuid maker_id FK "NULL = starter list"
        text name
        text kind "filament | resin"
        numeric bed_x_mm
        numeric bed_y_mm
        numeric bed_z_mm
        boolean from_memory "sizes not checked against a manual"
    }
    designs {
        uuid id PK
        uuid maker_id FK
        text name
        text source "built | drawing | surprise"
        timestamptz updated_at
    }
    design_revisions {
        uuid id PK
        uuid design_id FK
        integer revision "unique per design"
        jsonb spec "pieces, squish, texture"
        text engine_version
    }
    mould_jobs {
        uuid id PK
        uuid revision_id FK
        uuid printer_profile_id FK
        numeric size_mm "10-400"
        text status "queued | running | done | failed"
        integer attempts "max 3"
        text claimed_by
        timestamptz heartbeat_at
        jsonb facts
        jsonb checks
        integer made_in_ms
    }
    mould_parts {
        uuid id PK
        uuid job_id FK
        text part "top | bottom | toy"
        text file_path
        integer triangles
        numeric volume_mm3
        boolean watertight
        boolean read_back_ok
    }
    file_deletions {
        bigint id PK
        text path
        timestamptz done_at
    }
```

## Tables that are built

| Table | Holds | On delete |
|---|---|---|
| `makers` | A child, by nickname only | Deletes all their designs, revisions, jobs, parts and own printers |
| `printer_profiles` | Build volume of a printer. The 15 starter printers have `from_memory = true` | A printer used by a job can't be deleted (`RESTRICT`) |
| `designs` | Each squishie project | Cascades to revisions |
| `design_revisions` | Every saved version of the shapes. **Never changes** (trigger) | Cascades to jobs |
| `mould_jobs` | Each request for a mould, and the job queue | Cascades to parts |
| `mould_parts` | The STL files: top, bottom, and the toy itself | Queues the file for deletion on disk |
| `file_deletions` | Files to remove from disk; the engine marks them done | — |
| `mould_overview` (view) | Every job in plain words | — |

## Rules the database enforces

- A design revision has at least one piece and never changes; changes make a new revision.
- A mould job must have a size between 10 and 400 mm.
- A job can only be **done** with a top and a bottom half that are both watertight *and* read back from disk successfully (checked at commit).
- `claim_job(worker)`: several engines can take jobs at once and never get the same one (`SKIP LOCKED`). A job whose engine stops for 2 minutes goes to another; after 3 tries it is marked failed.
- `complete_job(...)` saves parts and status together, or nothing.
- `fail_job(..., retry)`: a design that can't be moulded (too big, bad shape) fails at once; an engine error is retried.
- The engine keeps the files of each design's 3 newest moulds.

## Planned (not built yet)

| Area | Planned tables | Why |
|---|---|---|
| Design | `components`, `component_effects`, `joins`, `drawings` | Each piece, stretch/squish and join as its own row instead of inside `spec` |
| Moulds | `mould_features` (pins, vents, funnel), `mould_checks`, `mould_warnings` | Query checks and warnings across all moulds |
| Materials | `squishy_mixes`, `print_materials`, `mix_material_fits` | Which pour mixes work with which print plastics |
| People | `guardians`, `consents`, `share_codes` | Parent or teacher consent and safe sharing before any public launch |
| Engine quality | `engine_versions`, `bench_runs`, `bench_results` | Keep every 10,000-design run in the database |
| Real world | `prints`, `casts` | How real prints and poured squishies turned out |
