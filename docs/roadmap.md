# Roadmap

Status: implemented (2026-11-25)
Companion: `docs/architecture.md`

Phases are ordered by dependency. Each phase has an exit criterion that can be verified
without judgment calls. Effort is relative (S/M/L), not a date.

---

## Phase 0 — Foundations (M)

Status: implemented (2026-11-25) — `vts init`, `vts validate`, `vts doctor`, validators,
templates, and reference language packs.

Goal: a valid empty workspace and a documented contract.

Deliverables:

- Repository layout: `skills/`, `engine/`, `languages/`, `templates/`, `docs/`, `tests/`.
- `templates/series.yaml`, `templates/glossary.yaml`, `templates/characters.yaml`.
- Language packs: `en`, `es`, `_template.yaml`, and `languages/README.md`.
- `vts init` and `vts doctor` skeletons.
- Manifest and ledger validators (schema + cross-references).
- `.gitignore` covering media, `temp/`, caches, and evidence.

Exit criteria:

- `vts init` creates a workspace that validates.
- `vts doctor` reports missing tools and packs without crashing.
- A malformed manifest or ledger produces a precise error, not a stack trace.
- No media processing code yet.

---

## Phase 1 — Context and series onboarding (M)

Status: implemented (2026-11-25) — `vts series add`, `vts context extract|confirm|reject|view`,
deterministic skill rendering, generated Markdown views, and a read-only guard for context.

Goal: a user can onboard a series end-to-end and get a usable ledger and skill.

Deliverables:

- `series-onboarding` and `context-curation` skills.
- Candidate extraction (names, recurring terms) from source subtitles.
- Append-only ledger writes with `status`, `evidence`, `supersedes`.
- Confirmation workflow (propose → confirm/reject) with no automatic promotion.
- Deterministic per-series skill generator from `templates/`.
- Markdown views generated from YAML (glossary, cast and gender guide).
- Read-only guard for `contexto/`.

Exit criteria:

- Onboarding a synthetic series produces directories, manifest, ledger seeds, and a thin
  series skill, with zero code edits.
- Confirmed entries survive regeneration; proposals never override confirmed entries.
- Writing to `contexto/` fails with a clear error.

---

## Phase 2 — Subtitle core (L)

Status: implemented (2026-11-25) — `vts source|retime|render|registry`, retime/align reports,
tag-preserving conversion, verified registry entries with fingerprints, root aggregate, and
the sourcing/translation/render/registry skills.

Goal: source resolution, translation support, render, and registry for one episode.

Deliverables:

- `subtitle-sourcing`: embedded/local/external resolution, provenance record.
- `subtitle_retime` and `subtitle_align` ported and parameterized (no series names).
- SRT/ASS/VTT conversion with tag preservation.
- Translation contract: glossary injection, cue integrity, no unrequested cue changes.
- `subtitle-render`: MKV softsub default, MP4 hardsub on explicit request.
- `delivery-registry`: registry writes only after verification, `sub=<sha8>` fingerprint,
  root aggregate generation.
- `vts retime`, `vts render`, `vts registry`.

Exit criteria:

- One episode translated by the model, rendered as MKV softsub, registered with fingerprint.
- An external subtitle retimed against an embedded track with a report.
- Rendering without an explicit format produces softsub and correct track metadata.
- A corrected subtitle marks its delivery as `regenerate` on the next run.

---

## Phase 3 — QA and gate (L)

Status: implemented (2026-11-25) — manifest-driven inventory, `pending`/`defects`/`reviews`
projections, content language detection, cue integrity, spelling queue, gender concordance,
waivers, baseline regressions, and JSON evidence.

Goal: the gate is trustworthy and language-aware.

Deliverables:

- Inventory engine: manifest-driven discovery, keys, duplicates, deferrals, non-deliverables.
- `pending` and `defects` projections with separate exit semantics.
- Integrity checks: identical/overlapping cues, empty cues, misalignment.
- Content-based language classification using pack stopwords.
- Spelling: `hunspell`/`aspell` backends, proper-noun allowlist, contextual review queue.
- Agreement/gender: `characters.yaml` cross-check, neutralization reporting.
- Waivers with mandatory reason.
- Baseline comparison and evidence JSON under `.vts/evidence/`.
- Self-tests with fixtures; no dependency on a real corpus.

Exit criteria:

- A deliberately broken deliverable fails with the specific check id.
- A clean deliverable passes with exit 0 and a JSON report.
- A language pack with `spelling: none` reports `not-supported` and does not fail.
- `vts qa --gate` is the only accepted closing evidence in skill docs.

---

## Phase 4 — Burned-in subtitle removal (L)

Status: implemented (2026-11-25) — calibration from sampled frames, section inventory and
10-minute gate, `mkv-softsub-clean` and explicit opaque mode, before/after verification.

Goal: port the most valuable specialized asset with a safe workflow.

Deliverables:

- `burned-subtitle-removal` skill and ported engine (`remover_subs_quemados` family).
- Calibration per source, inventory build, temporal reconstruction, render, verify.
- Mandatory 10-minute continuous-section gate before a full file.
- Delivery as `mkv-softsub-clean`; audio copied, video re-encoded with documented settings.
- Opaque subtitle mode as an explicit exception (`mp4-hardsub-opaque`).
- Evidence: before/after frames and the calibration parameters.

Exit criteria:

- A calibration run on a sample produces parameters and a validated 10-minute section.
- Verification distinguishes "removed" from "masked" and reports which one happened.
- The full-file path is blocked until the section gate passes.

---

## Phase 5 — Sharing (M)

Status: implemented (2026-11-25) — README, installation matrix, example workspace,
`link-skills`, versioning policy, language-pack guide, and Windows/Linux CI.

Goal: someone who is not the author can use it.

Deliverables:

- README with a five-minute quick start, requirements, and a worked example.
- Skill docs consistent in English; conversation language independent.
- Example workspace (text-only fixtures, no copyrighted media).
- Install matrix: manual copy vs CLI; Windows and Linux.
- Versioning policy for manifests, ledgers, and packs; migration notes.
- CI: lint, schema validation, unit tests, self-tests.
- Contribution guide for language packs and new runtime targets.

Exit criteria:

- A clean machine can go from clone to a passing `vts doctor` and a rendered fixture
  episode following the README only.
- A new language pack can be added without touching Python.
- Every schema change ships with a migration note.

---

## Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Language detection for arbitrary languages | Wrong language classified as target | Pack stopwords + `indeterminate` finding; never guess |
| Spelling without dictionaries | False confidence | `none` degrades explicitly; LLM review queue |
| Burned-sub removal portability | Works only on the original sources | Parameters from calibration, not series names; section gate |
| Schema drift across shared workspaces | Broken installs | `schema` version, validators, migration notes |
| Thin series skills still drift | Inconsistent behavior | Generate deterministically; procedures only in shared skills |
| Windows path and encoding issues | Silent failures | Path helpers, UTF-8 everywhere, tests on both platforms |
| Scope creep during port | Never ships | Phase exit criteria; specialized removal isolated in phase 4 |

---

## Out of scope

- aspec/ancleto workflow artifacts.
- GUI.
- Hosted service.
- Automatic translation, automatic gender assignment, automatic ledger promotion.
