# Architecture

Status: proposal (no pipeline code yet)
Scope: generic, shareable toolkit for subtitle translation and video delivery
Language of the artifact: English (documentation, schemas, skills)
User-facing conversation language: whatever the user speaks

---

## 1. Purpose

This repository turns a personal subtitle-translation workspace into a reusable system that
anyone can install. It must support:

- Any source and target language, declared by the user (no hardcoded language pair).
- Per-series skills generated on demand, without duplicating procedures.
- A context ledger (terms, characters, gender evidence) that grows while translating.
- Spell checking, gender/agreement validation, and subtitle integrity checks.
- Removal of burned-in subtitles with scripts.
- Video delivery (softsub by default, hardsub when explicitly requested).
- A delivery registry that is the single source of truth for what was produced.

It is built in Python and driven by skills that an agent runtime (OpenCode and compatible
runtimes) can load.

---

## 2. Design principles

These are invariants. They are cheap to state and expensive to violate.

1. **Timings come from our copy of the video.** An external subtitle contributes text, never
   timing. Retiming is mandatory for external subtitles; manual cue stretching is forbidden.
2. **The context ledger is append-only.** Confirmed knowledge is never silently overwritten.
   New findings are added with `status: proposed` and promoted only by explicit confirmation.
3. **Languages are data.** Every language-specific behavior (detection, spelling, punctuation,
   gender) lives in a language pack, not in engine code.
4. **Capabilities degrade explicitly.** If a language pack cannot support a check, the check
   reports `not-supported`; it never passes silently and never invents a result.
5. **Translation is done by the model, line by line.** No machine-translation scripts. The
   glossary is the authoritative vocabulary.
6. **The registry is the truth for generation.** The filesystem is never scanned to infer what
   was produced. The subtitle filesystem is the truth for what was translated.
7. **Closing requires measurement.** A claim of "complete" or "0 findings" must cite the run:
   evidence JSON, date, and exit code.
8. **A per-series skill is a thin pointer, not a copy.** Procedures live in shared skills; the
   series skill only carries series data and exceptions.
9. **User-provided context is read-only.** Derived knowledge is written to the series state
   directory, never into the user's `contexto/`.
10. **No work is pushed anywhere.** Git is local unless the user explicitly asks otherwise.

---

## 3. Layers

```text
┌──────────────────────────────────────────────────────────────────┐
│ 1. SKILLS  (this repo, English, runtime-agnostic markdown)       │
│    onboarding · context-curation · sourcing · translation        │
│    qa · render · burned-subtitle-removal · delivery-registry     │
│    language-pack-authoring                                       │
├──────────────────────────────────────────────────────────────────┤
│ 2. ENGINE  (this repo, Python, deterministic operations only)    │
│    retime · align · inventory · gate · spell · gender            │
│    render · registry · context-extract                           │
│    + language packs (data)                                       │
├──────────────────────────────────────────────────────────────────┤
│ 3. WORKSPACE  (created by the user, not shared)                  │
│    series/<code>/  media + state + user-provided context         │
│    .vts/           config, cache, evidence                       │
└──────────────────────────────────────────────────────────────────┘
```

The engine does not translate. Translation, glossing, and gender decisions are model work
constrained by the ledger and the language pack.

---

## 4. Workspace layout

A workspace is any directory initialized with `vts init`.

```text
<workspace>/
  series/
    <code>/
      series.yaml               # manifest: paths, languages, delivery, keys
      glossary.yaml             # term ledger
      characters.yaml           # cast ledger, includes gender evidence
      generated.md              # delivery registry for this series
      Original/                 # source videos
      Subtitulos/
        Originales/             # source subtitles
        Generados/              # translated subtitles
      Generados/                # rendered videos (moved out afterwards)
      contexto/                 # optional, user-provided, read-only
      temp/                     # scratch, gitignored
  .vts/
    config.yaml                 # workspace defaults
    cache/                      # ffprobe durations, tracks, extracted text
    evidence/                   # gate runs, retime reports, audit JSON
  generated.md                  # optional aggregate, derived from series registries
```

Rules:

- One directory per series; `<code>` is a slug, stable and unique.
- `contexto/` is optional. Its location is configurable in `series.yaml`
  (`paths.context`), so it may live outside the workspace. It is never written.
- `Original/` holds videos only; subtitles never live beside videos.
- `temp/` is disposable and gitignored.
- The aggregate `generated.md` at the root is generated from the per-series registries and
  never edited by hand.

---

## 5. Series manifest

`series/<code>/series.yaml` is the machine-readable contract. See `templates/series.yaml`
for the annotated instance template.

Top-level fields:

| Field | Meaning |
|---|---|
| `schema` | Manifest schema version (`1`) |
| `code` | Stable slug used by the engine and by skill names |
| `name` | Human-readable title |
| `languages.source` | Ordered list of accepted source languages, or `[auto]` |
| `languages.target` | Target language code (single) |
| `paths` | Relative (or absolute) paths for media, subtitles, deliveries, context |
| `delivery.format` | `mkv-softsub` (default), `mp4-hardsub`, `mkv-softsub-clean`, `mp4-hardsub-opaque` |
| `delivery.subtitle_name` | Naming template for the target subtitle, e.g. `{key}_esp.ass` |
| `delivery.video_name` | Naming template for the delivery, e.g. `[TRM] KRZAM{key}.mkv` |
| `keys` | Rules that turn a filename into an episode key |
| `qa` | Waiver file, guide reference, optional baseline |
| `registry` | Path to this series' registry |
| `status` | `active` or `completed` |

Key resolution:

- Rules are evaluated in order; the first rule that produces a value wins.
- Supported rule types: `contains`, `contains_all`, `regex` (first match), `literal`,
  `strategy: single`.
- `pad` normalizes numeric keys (`2`, `3`, or `decimal`).
- `map` applies explicit overrides after resolution (e.g. `"32": "32A"`).

The engine reads this file. No script keeps its own list of series.

---

## 6. Context ledger

Context is the accumulated knowledge that makes later translations consistent: terms,
names, characters, evidence of gender, and register. It is split into two machine-readable
ledgers plus an optional human-readable reference directory.

### 6.1 Lifecycle

```text
seed        contexto/ + source subtitles + official cast (when the user has it)
   │
extract     engine proposes candidate names and recurring terms
   │
confirm     user and/or model promote candidates to status: confirmed
   │
translate   translation reads confirmed entries only
   │
discover    new term or character found mid-work → append status: proposed
   │
validate    QA consumes confirmed entries; open gender → neutralize or flag
```

### 6.2 Entry states

| Status | Meaning | Consumers |
|---|---|---|
| `proposed` | Detected but unconfirmed | Reported, never enforced |
| `confirmed` | Human- or model-validated with evidence | Enforced by translation and QA |
| `rejected` | Considered and discarded | Kept for history, ignored |
| `retired` | Was valid, no longer used | Kept for history, ignored |

Rules:

- Every entry requires `evidence`: a `file:line` pointer, a URL, or `user-confirmation`.
- An entry without evidence cannot be `confirmed`.
- Promotion from `proposed` to `confirmed` is explicit; the engine never does it.
- Superseding an entry appends a new entry with a `supersedes` field. History is preserved.
- Ledgers are machine-owned: the engine rewrites them on every change and does not preserve
  hand-written comments. Keep prose in the generated Markdown views.

### 6.3 Glossary entries

Fields: `term`, `aliases`, `translation`, `action` (`keep`, `translate`, `transliterate`),
`category` (`name`, `term`, `move`, `sign`, `song`, `other`), `status`, `evidence`,
`episodes`, `notes`.

### 6.4 Character entries

Fields: `name`, `aliases`, `gender` (`m`, `f`, `mf`, `?`, `n`), `gender_evidence`,
`register` (e.g. `formal`, `informal`, `usted`), `status`, `notes`.

Gender semantics:

- The field is meaningful only when the target language pack declares
  `grammatical_gender: true`.
- `?` means "no verified evidence". The translation must neutralize the line instead of
  guessing. Neutralization templates come from the language pack.
- A previous translation in the target language is never evidence of gender.
- Evidence priority: official cast, explicit user confirmation, source subtitle markers,
  reference subtitles in a language that marks gender.

### 6.5 Human-readable views

The canonical artifacts are YAML. Optional Markdown views (glossary table, cast and gender
guide) are generated from them for review. Generated views are marked as such and are never
edited by hand.

---

## 7. Language packs

A language pack is a YAML file in `languages/<code>.yaml`. It declares what the engine may
check for that language. See `languages/_template.yaml`, `languages/en.yaml`,
`languages/es.yaml`.

Contract:

| Section | Purpose |
|---|---|
| `code`, `name`, `script` | Identity and script family |
| `roles` | `source`, `target`, or both |
| `grammatical_gender` | Enables agreement checks and neutralization |
| `checks` | Capability map: `spelling`, `punctuation`, `gender_concordance`, `residual_source` |
| `detection` | Stopwords and thresholds for content-based language identification |
| `spellcheck` | Backend (`hunspell`, `aspell`, `none`) and dictionary id |
| `punctuation` | Language-specific marks (e.g. `¿`, `¡`) |
| `gender` | Neutralization templates and value set |
| `style` | Honorifics, register notes, line-length guidance |

Degradation rules:

- `checks.spelling: none` → spell stage reports `not-supported`, gate does not fail.
- `detection: none` → language by content is `indeterminate`, reported as a finding.
- Missing pack for a language → `vts doctor` reports it, and the stage is skipped explicitly.
- A pack never changes engine behavior by code path; only through declared capabilities.

Spell strategy is hybrid and context-adaptive, mirroring distribution (D2):

| Context | Deterministic pass | Model pass |
|---|---|---|
| Dictionary available | Candidate list from `hunspell`/`aspell` | Grammar, agreement, context, proper nouns |
| No dictionary | `not-supported` | Full review queue; never auto-fixed |
| Short or stylized cue | Skipped by threshold | Reviewed in context |

The engine reports candidates; it never rewrites text. The model resolves each candidate by
reading the full line, and the gate only fails on confirmed defects.

Language packs ship for English and Spanish as references. Other languages are added by
users with `language-pack-authoring`; no Python changes are required.

---

## 8. Pipeline

```text
                    ┌─────────────┐
   video + subs ───▶│  sourcing   │──▶ subtitle base (text) + timing grid
                    └─────────────┘
                           │
                    ┌─────────────┐
                    │ translation │◀── glossary (confirmed) + characters
                    └─────────────┘
                           │
                    ┌─────────────┐
                    │     qa      │──▶ findings + gate exit code + evidence JSON
                    └─────────────┘
                           │
                    ┌─────────────┐
                    │   render    │──▶ delivery (softsub default)
                    └─────────────┘
                           │
                    ┌─────────────┐
                    │  registry   │──▶ generated.md + subtitle fingerprint
                    └─────────────┘
```

Stage contracts:

| Stage | Input | Output | Deterministic |
|---|---|---|---|
| sourcing | video, local/external subtitle | base subtitle on our timing grid | yes (retime) |
| context | source subtitle, `contexto/`, cast | proposals in ledger | partially (extraction) |
| translation | base subtitle, confirmed ledger | target subtitle | no (model) |
| qa | source + target + registry | findings, exit code, JSON | yes |
| render | video + target subtitle | delivery file | yes |
| registry | verified delivery | registry entry with fingerprint | yes |

Rules that carry over unchanged:

- A local or embedded subtitle is translated as-is; nothing is retimed.
- An external subtitle is retimed against our embedded track before use, and its provenance
  (file, language, release, URL) is recorded under `.vts/evidence/`.
- Cues that cannot be aligned are resolved line by line against the video.
- Burned-in subtitles are removed by default (`mkv-softsub-clean`); an opaque box is an
  explicit, per-request exception.
- Default delivery is MKV softsub with `-c copy` and the target track tagged with its
  language and a human title.

---

## 9. QA and gates

Two projections over the same inventory:

| Projection | Answers | Fails the run |
|---|---|---|
| `pending` | what still needs translating, rendering, regenerating, or cleaning | no (queue) |
| `defects` | what is wrong with what was already done | yes (exit 1) |

Checks:

| # | Check | Fails when |
|---|---|---|
| 1 | Coverage | a source video has no registry entry and is not declared deferred |
| 2 | Track language | the delivery track is not in the target language by content |
| 3 | Integrity | a target cue is identical or ≥80% overlapping with the source at the same timestamp, empty, or misaligned |
| 4 | Registry reconciliation | the root aggregate is not the exact union of series registries |
| 5 | Fingerprint | a registry entry's `sub=` hash does not match the current subtitle |
| 6 | Spelling | a candidate is confirmed as an error after contextual review |
| 7 | Agreement/gender | a line contradicts a confirmed gender, or a series has translated subtitles and no cast ledger |
| 8 | Waivers | a waiver lacks a reason or points to a non-existent file/cue |

Capability-aware behavior:

- Checks 6 and 7 only run when the language pack declares support.
- A skipped check is reported as `not-supported`, with the reason and pack code.
- The gate's exit code is the only evidence of completeness. Findings are emitted as JSON
  under `.vts/evidence/` with a timestamp and the manifest used.

Waivers: `Subtitulos/audit-waivers.txt`, one per line, `<file> <#cue|*> <reason>`.
A waiver reports `exempt`; it does not erase the finding and it cannot hide an unexplained
untranslated line.

---

## 10. Per-series skills

The user asked for one skill per series. That skill is generated and thin.

```text
.opencode/skills/<code>-translation/SKILL.md
```

It contains only:

- frontmatter (`name`, `description`)
- series identity and languages
- delivery format and naming templates
- pointers to shared skills for each stage
- paths to `glossary.yaml`, `characters.yaml`, `generated.md`, `contexto/`
- series-specific exceptions (e.g. font sizes for a non-1080p source)

It must not restate the shared procedure. Regenerating it is safe: data lives in YAML, not
in the skill.

The generator is part of `series-onboarding`/`series-skill-factory` and is deterministic.

---

## 11. Distribution and installation

The repository is meant to be shared. Distribution is **context-adaptive**: skills are the
entry point and work standalone; when the material lives in an initialized workspace, the
skills use the `vts` CLI for deterministic steps; without a workspace, they fall back to
manual instructions. Nothing requires the CLI to read or translate a subtitle.

- `vts init [dir]` scaffolds a workspace, asks for languages, and validates the result.
- `vts validate [dir]` runs schema and cross-reference checks only.
- `vts doctor` checks Python, ffmpeg/ffprobe, packs, manifest validity, and skill linkage.
- `vts series add <code>` creates the series directory, ledgers, registry, and thin skill.
- `vts context extract|confirm|reject|view` builds and renders the context ledger.
- `vts skill render --series <code>` regenerates the thin series skill deterministically.
- `vts link-skills` copies or links `skills/*` into the runtime skill directory
  (`.opencode/skills` by default, configurable).
- `vts source` resolves local, embedded, or external subtitles and records provenance.
- `vts retime` aligns and retimes an external subtitle against our copy.
- `vts translate brief|check` prepares and verifies the translation contract.
- `vts render` renders, verifies with ffprobe, and registers a delivery.
- `vts registry show|aggregate` inspects series registries and rebuilds the root aggregate.
- `vts qa` runs inventory, integrity, language, spelling, gender, waivers, and baseline.
- `vts burned hydrate|calibrate|inventory|recover|render|verify` removes burned-in text.

Manual installation is supported: copy `skills/` and `languages/` into a runtime skill
directory, and run the Python entry points directly. The CLI is convenience, not a runtime
dependency.

Portability:

- Windows and Linux first-class.
- `ffmpeg`/`ffprobe` resolution: explicit path in `.vts/config.yaml`, then `PATH`, then a
  portable distribution inside the workspace (`ffmpeg-*/bin/ffmpeg[.exe]`).
- No network access is required by the engine. Web subtitle search is performed by the agent
  under user authorization; provenance is recorded.

---

## 11.1 Vocabulary convention

To avoid a half-translated schema:

- **English:** schema keys, statuses, check ids, CLI verbs, docs, skills, engine output.
  Examples: `status: confirmed`, `pending`, `defects`, `not-supported`, `regenerate`,
  `missing_fingerprint`.
- **Spanish (kept for compatibility with existing workspaces):** media folder defaults
  (`Original/`, `Subtitulos/Originales/`, `Subtitulos/Generados/`, `Generados/`) and the
  typed registry section headings (`## Diferidos`, `## Duplicados`, `## No entregable`).
  Both are configurable or parsed as-is; renaming them would break existing corpora for no
  functional gain.

## 12. Non-goals

- Built-in machine translation.
- Shipping third-party copyrighted media or subtitles.
- A GUI.
- The aspec/ancleto lifecycle (excluded by decision).
- Automatic promotion of context entries or automatic gender assignment.

---

## 13. Decisions to confirm

| # | Decision | Proposed | Status |
|---|---|---|---|
| D1 | Distribution | context-adaptive: skills work standalone; `vts` is used when a workspace exists; manual copy supported | accepted |
| D2 | Spell backend | hybrid, context-adaptive: dictionary (`hunspell`/`aspell`) when available, LLM review for grammar and context; pack declares capabilities | accepted |
| D3 | Gender storage | field in `characters.yaml`; neutralization in language pack; Markdown view generated | proposed |
| D4 | `contexto/` | read-only, path configurable, never written | proposed |
| D5 | MVP scope | phases 0–3; burned-subtitle removal in phase 4 | accepted |
| D6 | Registry | per-series `generated.md` is primary; root aggregate is derived | proposed |
| D7 | Skill tree | single source in `skills/`; no generated mirror inside this repo | proposed |
| D8 | Vocabulary | English schema/statuses; Spanish folder and registry defaults for compatibility | proposed |
