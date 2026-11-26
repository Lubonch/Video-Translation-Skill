# Versioning and migrations

The toolkit stores machine-readable state: workspace config, series manifests, ledgers,
language packs, registries, calibration, and QA evidence. This document defines how those
schemas evolve.

## Current versions

| Artifact | Field | Current |
|---|---|---|
| Workspace config | `schema` | 1 |
| Series manifest | `schema` | 1 |
| Glossary / characters ledger | `schema` | 1 |
| Language pack | `schema` | 1 |
| Registry | markdown contract | 1 |
| Retime report | `schema` | 1 |
| QA evidence | `schema` | 1 |
| Burned calibration | `schema` | 1 |

The tool package follows semantic versioning (`MAJOR.MINOR.PATCH`).

## Compatibility policy

- **Patch** — bug fixes only. No schema or behavior change that invalidates existing
  workspaces.
- **Minor** — additive, backwards-compatible changes: new optional fields, new checks, new
  commands. Old files keep validating.
- **Major** — breaking changes: renamed or removed fields, changed semantics, stricter
  required fields. A migration note and path are mandatory.

Additive changes do not bump the schema. If a workspace with an old file validates after the
upgrade, the schema remains the same.

## Changing a schema

1. **Decide** whether the change is additive or breaking.
2. **Bump** the schema number only for breaking changes. Update validators to accept the new
   version and reject unknown versions with a precise `path:field` error.
3. **Write the migration**:
   - a deterministic, idempotent transformation of each affected file;
   - a dry-run report of what would change;
   - no silent rewrites of user-authored `contexto/` content.
4. **Publish notes** in the release and in this document under "Migrations".
5. **Test**: a fixture at the old schema migrates and validates; a fixture at the new schema
   validates; an unknown version fails clearly.

## Migrations

No breaking migrations have shipped yet. The registry below is append-only.

### Format

```text
## vX.Y.Z — <short title>
- Artifact: <config|manifest|ledger|pack|registry|evidence>
- From schema: <n> → <m>
- Command: <exact command>
- Effect: <what changes and what does not>
- Reversible: yes|no
```

## Manual recovery

Machine files are authoritative; Markdown views are derived and safe to delete.

- `glossary.yaml` / `characters.yaml`: append-only. Never delete history to "fix" a value;
  add a new entry with `supersedes`.
- `generated.md`: reregenerate the root aggregate with `vts registry aggregate`. If a series
  registry is inconsistent, fix it from verified outputs, not from the folder contents.
- `.vts/evidence/`: safe to archive. QA evidence is the closing proof; do not delete the run
  you cite.
- Calibration: source-specific. Never reuse it after changing the source file; recalibrate.

## Downstream packs and examples

Language packs follow the same schema policy. A pack that declares a capability the engine
does not implement must be changed to declare `none` rather than silently promising support.
The example workspace is kept compatible with the current schema and is validated in CI.
