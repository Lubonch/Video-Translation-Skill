# Video translation skills

A shareable, language-agnostic toolkit for translating subtitles and delivering video. It is
built for people who translate series, movies, and stage plays with a model in the loop, and
who need the mechanical parts — sourcing, retiming, verification, QA, rendering, and
bookkeeping — to be deterministic and auditable.

The repository is deliberately split into three layers:

- **Skills** — shared procedures for onboarding, sourcing, translation, QA, rendering,
  burned-in subtitle removal, and delivery.
- **Engine** — deterministic Python for validation, retiming, inventory, gate, spelling,
  concordance, render, and registry. It never translates.
- **Workspace** — your series, videos, subtitles, context, and ledgers. The only part that is
  not shared.

Translation is done by the model, line by line, against a confirmed glossary. The engine
measures, verifies, and records.

---

## Table of contents

- [Why this exists](#why-this-exists)
- [Design principles](#design-principles)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Workspace layout](#workspace-layout)
- [Data contracts](#data-contracts)
- [Workflows](#workflows)
- [CLI reference](#cli-reference)
- [Statuses and exit codes](#statuses-and-exit-codes)
- [Defaults and exceptions](#defaults-and-exceptions)
- [Skills](#skills)
- [Example workspace](#example-workspace)
- [Testing and CI](#testing-and-ci)
- [Troubleshooting](#troubleshooting)
- [Limitations and out of scope](#limitations-and-out-of-scope)
- [Documentation](#documentation)
- [License](#license)

---

## Why this exists

Most subtitle pipelines fail in the same places:

1. **The timing grid is borrowed.** An external subtitle brings its own timings, often for a
   different release, and every later step inherits the drift.
2. **Terminology lives in someone's head.** Names, honorifics, and invented words are decided
   once, then forgotten or contradicted.
3. **Gender and register are guessed.** An unknown character silently becomes masculine, or a
   role becomes evidence of gender.
4. **Completion is claimed, not measured.** A folder full of files is treated as progress, and
   nobody can prove what was generated from which subtitle.
5. **Language assumptions are hard-coded.** Adding a language requires editing code instead of
   data.

This toolkit makes the grid, the vocabulary, the language capabilities, and the delivery state
explicit. The engine refuses to guess: when a capability is missing, it reports
`not-supported`; when a check cannot classify, it reports `indeterminate`.

---

## Design principles

| Principle | Consequence |
|---|---|
| **Our copy is the grid** | Local and embedded subtitles are used as-is. External subtitles are retimed against our track and discarded as a text base if the residual does not improve. |
| **Context is a ledger** | Glossary and cast are append-only YAML with `status` and evidence. The engine proposes; only an explicit user command confirms. |
| **Languages are data** | Detection, spelling, punctuation, gender, and style come from `languages/<code>.yaml`. No language codes in Python logic. |
| **Translation is model work** | No machine translation, no bulk replacements, no automatic cue changes. The engine prepares a brief and checks the result. |
| **The registry is the truth** | `generated.md` answers what was generated. The output folder never does. Every entry carries a subtitle fingerprint. |
| **Closing is measured** | A QA gate run with JSON evidence is the only accepted proof of completeness. Pending work is a queue; defects fail. |
| **Exceptions are explicit** | Hardsub, opaque boxes, and other non-default choices are requested, named, and documented. |
| **Skills work alone** | The CLI is a convenience. A user with only skills and subtitle files can still read, translate, and review. |

---

## Requirements

| Requirement | Needed for | Notes |
|---|---|---|
| Python 3.10+ | CLI, validation, QA, rendering orchestration | Skills alone do not need it |
| PyYAML 6+ | CLI | Installed as a package dependency |
| `ffmpeg` | Embedded subtitle extraction, render, burned-in removal | Resolved from config, `PATH`, or `ffmpeg-*/bin/` |
| `ffprobe` | Probing and delivery verification | Ships with ffmpeg |
| `hunspell` or `aspell` | Deterministic spelling candidates | Optional; a pack may declare `spelling: none` |

Windows and Linux are first-class. Paths are handled with `pathlib`, files are read and written
as UTF-8, and executable suffixes are resolved per platform.

`ffmpeg`/`ffprobe` resolution order:

1. Explicit path in `.vts/config.yaml`.
2. `PATH`.
3. Portable distribution inside the workspace: `ffmpeg-*/bin/ffmpeg` or `ffmpeg-*/bin/ffmpeg.exe`.

A broken explicit path is an error. A missing tool is a warning until a command needs it.

---

## Installation

### With pip

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -e .
vts --version
```

### Without installing the package

```bash
# Linux/macOS
PYTHONPATH=engine python -m vts --version

# Windows PowerShell
$env:PYTHONPATH="engine"; python -m vts --version
```

The package entry point is `vts = vts.cli:main`; `python -m vts` works with the engine on
`PYTHONPATH`.

### Manual skill installation

The CLI is not required to read, translate, or review subtitles.

1. Copy `skills/` into your runtime skills directory, for example `.opencode/skills/`.
2. Copy `languages/*.yaml` to a readable directory. Put them in `.vts/languages/` or point
   `VTS_LANGUAGES` at the directory.
3. Optionally install through the CLI:

   ```bash
   vts link-skills --mode copy --force my-workspace
   ```

`--mode link` creates a directory symlink (or a Windows junction) when permitted. If linking
fails on Windows, use `--mode copy`.

Full matrix: [docs/installation.md](docs/installation.md).

---

## Quick start

```bash
# 1. Create a workspace and check the environment
vts init my-workspace --name "My Workspace" --target es
vts doctor my-workspace

# 2. Onboard a series
vts series add demo --name "Demo Series" --target es --source en my-workspace

# 3. Put sources in place
#    series/demo/Original/01.mkv
#    series/demo/Subtitulos/Originales/01.srt

# 4. Resolve the base subtitle and record provenance
vts source --series demo --key 01 my-workspace

# 5. Propose terms and characters, then confirm with evidence
vts context extract --series demo my-workspace
vts context view --series demo my-workspace
vts context confirm --series demo --kind character --name "Minami" --gender f \
  --evidence "01.srt:2" my-workspace

# 6. Translate with the model using the confirmed context
vts translate brief --series demo --key 01 \
  --out .vts/cache/demo-01.brief.json my-workspace

# 7. Check the translated subtitle's structure, timings, and tags
vts translate check --base <base.srt> --target <translated.ass> my-workspace

# 8. Render MKV softsub, verify with ffprobe, and register the delivery
vts render --series demo --key 01 my-workspace

# 9. Close the batch with the gate and its JSON evidence
vts qa --series demo --gate my-workspace
```

The example workspace at [examples/demo-workspace](examples/demo-workspace) validates and
passes the gate without media:

```bash
vts validate examples/demo-workspace
vts qa --series demo examples/demo-workspace
```

---

## Workspace layout

```text
my-workspace/
  .vts/
    config.yaml              # workspace defaults, tools, runtime skills dir
    cache/                   # scratch files (git-ignored)
    evidence/                # provenance, retime reports, QA, calibration
  series/
    demo/
      series.yaml            # manifest: languages, paths, delivery, keys, QA
      glossary.yaml          # append-only term ledger
      characters.yaml        # append-only cast and gender ledger
      generated.md           # series delivery registry
      views/
        glossary.md          # generated, never authoritative
        characters.md        # generated, never authoritative
      Original/              # our video copy
      Subtitulos/
        Originales/          # source subtitles
        Generados/           # target subtitles
      Generados/             # verified deliveries (moved out later)
      contexto/              # user-provided reference material, READ-ONLY
      temp/                  # scratch, clean ASS copies, cache
  generated.md               # derived aggregate of every series registry
```

Repository layout:

```text
engine/vts/                deterministic engine and CLI
skills/<skill>/SKILL.md    shared procedures
languages/<code>.yaml      declarative language packs
templates/                 manifest, ledgers, registry, thin series skill
docs/                      architecture, installation, packs, versioning, roadmap
examples/demo-workspace/   text-only example workspace
tests/                     synthetic fixtures, no copyrighted media
```

---

## Data contracts

### Workspace config — `.vts/config.yaml`

```yaml
schema: 1
workspace:
  name: My Workspace
defaults:
  target_language: es
  source_languages: [auto]     # [auto] or explicit codes
tools:
  ffmpeg: auto                  # auto | absolute path
  ffprobe: auto
runtime:
  skills_dir: .opencode/skills
```

`vts init` creates this file, `.vts/evidence/`, `series/`, and a `.gitignore` if one does not
exist. Running `init` again fails unless `--force` is passed.

### Series manifest — `series/<code>/series.yaml`

```yaml
schema: 1
code: demo
name: Demo Series

languages:
  source: [en]                  # [auto] classifies by content
  target: es                    # must have a language pack

paths:
  original: Original
  sub_source: Subtitulos/Originales
  sub_target: Subtitulos/Generados
  deliveries: Generados
  context: contexto             # read-only user material

delivery:
  format: mkv-softsub           # default
  subtitle_name: "{key}_es.ass"
  video_name: "{key}.mkv"
  # hardsub: { crf: 18, preset: veryfast }
  # clean:   { crf: 17, preset: medium }

keys:
  rules:
    - regex: '^(\d+)'
      pad: 2
    # - contains: "Special"
    #   key: special
    # - strategy: single
  map: {}                       # explicit key overrides

qa:
  guide: characters
  waivers: Subtitulos/audit-waivers.txt
  # baseline: .vts/evidence/baseline.json

registry: generated.md
status: active                  # active | completed
```

Key rules are evaluated in order; the first match wins. Supported rule types: `contains`,
`contains_all`, `regex`, `literal`, and `strategy: single`. `pad` accepts `2`, `3`, or
`decimal`.

### Glossary — `series/<code>/glossary.yaml`

Append-only. Replacing a confirmed value adds a new entry with `supersedes`; the old entry is
kept.

```yaml
schema: 1
series: demo
entries:
  - term: KAIJU
    aliases: []
    translation: KAIJU
    action: keep                 # keep | translate | transliterate
    category: term               # name | term | move | sign | song | other
    status: confirmed            # proposed | confirmed | rejected | retired
    evidence: "01.srt:1"         # file:line, URL, or user-confirmation
    episodes: ["01"]
    notes: Confirmed by the user.
```

Rules enforced by validation:

- `confirmed` requires a non-empty translation and real evidence.
- Duplicate terms need `supersedes`.
- `proposed` entries may have an empty translation.
- The engine never promotes entries.

### Characters — `series/<code>/characters.yaml`

```yaml
schema: 1
series: demo
entries:
  - name: Minami
    aliases: [Mina]
    gender: f                    # m | f | mf | ? | n
    gender_evidence: "01.srt:2"
    register: neutral
    status: confirmed            # proposed | confirmed | rejected | retired | open
    notes: Confirmed from dialogue.
```

Rules enforced by validation:

- `status: confirmed` with `gender: "?"` is invalid; use `open`.
- A known gender (`m`, `f`, `mf`) needs real evidence.
- `open` requires `gender: "?"`.
- Unknown gender is neutralized in translation; never defaulted to masculine.
- A previous target-language translation is terminology memory, never gender evidence.

### Language pack — `languages/<code>.yaml`

Declares what the engine may check for a language. Required sections: `schema`, `code`, `name`,
`script`, `roles`, `checks`, `detection`, `spellcheck`.

```yaml
schema: 1
code: es
name: Spanish
script: latin
roles: [target, source]
grammatical_gender: true

checks:
  spelling: hunspell             # hunspell | aspell | none
  punctuation: true
  gender_concordance: true
  residual_source: true

detection:
  stopwords: [el, la, de, que, es, no, ...]
  min_tokens: 3
  min_hits: 2

spellcheck:
  backend: hunspell
  dictionary: es_ES
  require_available: false
```

Missing capability → `not-supported`, never a silent pass. See
[docs/language-packs.md](docs/language-packs.md).

### Delivery registry — `series/<code>/generated.md`

Only `generated.md` answers what was generated. An entry is written only after the file passes
ffprobe verification.

```markdown
## Entregables

- 01.mkv <!-- sub=3f9ac21b -->
```

- `sub=` is `sha256(target subtitle)[:8]`.
- Re-rendering replaces the entry; it never duplicates it.
- A historical entry without `sub=` is reported as `missing_fingerprint` and completed on the
  next render.
- A changed subtitle makes the fingerprint mismatch and the inventory marks the delivery
  `regenerate`.
- Typed sections change the inventory: `Diferidos`, `Duplicados`, `No entregable`.

Example decisions:

```markdown
## Diferidos

- 07 — deferred for licensing

## Duplicados

- 08 -> 07 — identity verified by size and hash

## No entregable

- 09 — source video missing
```

### Evidence

Provenance and gate proof live under `.vts/evidence/`:

| File | Contents |
|---|---|
| `sourcing-<series>-<key>.json` | Local/embedded/external decision, SHA-256, language detection, release, URL |
| `retime-<series>-<key>.json` | Mode, offset/scale, coverage, residual before/after, per-cue report |
| `qa-<series>-<timestamp>.json` | Checks, findings, manifest hash, date, exit code |
| `baseline-<series>.json` | Frozen defect identifiers for regression detection |
| `burned-<series>-<key>-*.json` | Hydration, inventory, calibration, section gate, render, verify |

Evidence is safe to archive, but keep the QA run you cite as closing proof.

---

## Workflows

### 1. Onboard a series

```bash
vts init my-workspace --name "My Workspace" --target es
vts doctor my-workspace
vts series add demo --name "Demo Series" --target es --source en my-workspace
vts validate my-workspace
```

`series add` creates the directory tree, `series.yaml`, empty ledgers, the registry, and a thin
series skill at `<runtime.skills_dir>/demo-translation/SKILL.md`.

The target language must have a pack. If it does not, create the pack first; do not invent a
language code.

### 2. Curate context

```bash
vts context extract --series demo --min-hits 2 my-workspace
vts context view --series demo my-workspace
```

Extraction proposes capitalized sequences that look like names or terms. It never confirms,
translates, or assigns gender. Review the generated views, then confirm explicitly:

```bash
vts context confirm --series demo --kind term \
  --term KAIJU --translation KAIJU --action keep \
  --evidence "01.srt:1" my-workspace

vts context confirm --series demo --kind character \
  --name Minami --gender f --evidence "01.srt:2" my-workspace

vts context reject --series demo --kind term \
  --value "wrong candidate" --reason "not a name" my-workspace
```

Confirmed entries survive re-extraction. Rejected entries are not proposed again. Unknown
gender is represented as `?` with `status: open`.

`contexto/` is read-only: any operation that tries to write inside it is rejected.

### 3. Source and retime subtitles

```bash
# Resolve local or embedded material
vts source --series demo --key 01 my-workspace

# Import an external file with provenance and retime it against our copy
vts source --series demo --key 01 \
  --external subtitle.srt \
  --reference 01.mkv \
  --release "Demo.Release.1080p" \
  --url "https://example.invalid/subtitle" \
  my-workspace
```

Resolution order:

1. Local subtitle in `Subtitulos/Originales/` with the resolved key → used as-is.
2. Embedded text track in our video → extracted, classified by content, used as-is.
3. External subtitle → retimed against the embedded track; imported only if the residual
   improves. Otherwise it is discarded as a text base and may be kept only as glossary
   material.
4. No material → reported; resolve from audio or another source and record the decision.

Standalone retime:

```bash
vts retime --series demo \
  --base external.srt --reference 01.mkv \
  --mode auto --json my-workspace
```

Modes:

| Mode | Behavior |
|---|---|
| `auto` | Chooses global offset, linear fit, or snap, whichever lowers the residual |
| `global` | Applies a single median offset |
| `snap` | Snaps each confidently matched cue to the reference cue |

The report includes coverage, matched cues, scale, offset, median/max residual before and
after, and per-cue residuals. `vts retime` exits 1 when the result is not accepted.

### 4. Translate

```bash
vts translate brief --series demo --key 01 \
  --out .vts/cache/demo-01.brief.json my-workspace
```

The brief contains:

- confirmed glossary terms and their action (`keep`, `translate`, `transliterate`);
- confirmed cast, including unknown genders and neutralization guidance from the target pack;
- every cue with index, timing, style, actor, and raw text;
- proposed terms that must not be treated as decided;
- the translation rules.

Translate cue by cue with the model. Preserve cue count, order, timings, styles, and override
tags. Only visible text changes.

Check the result deterministically:

```bash
vts translate check --base base.srt --target 01_es.ass my-workspace
```

The check reports cue-count changes, timing drift, empty cues, identical source text, and
formatting-tag changes. Cross-format emphasis (`{\i1}` ↔ `<i>`) is compared semantically.

New terms and gender evidence discovered during translation are appended as `proposed`; they
are never auto-promoted.

### 5. Render

```bash
# Default: MKV softsub, video/audio copied, target track labelled
vts render --series demo --key 01 my-workspace

# Re-render after correcting the subtitle
vts render --series demo --key 01 --force my-workspace

# Explicit hardsub exception
vts render --series demo --key 01 --format mp4-hardsub my-workspace

# Inspect the command without rendering
vts render --series demo --key 01 --dry-run my-workspace

# Render without writing the registry
vts render --series demo --key 01 --no-register my-workspace
```

Default softsub command shape:

```text
ffmpeg -i video -i subtitle \
  -map 0:v:0 -map 0:a? -map 1:0 \
  -c copy \
  -metadata:s:s:0 language=<target> \
  -metadata:s:s:0 title="<readable title>" out.mkv
```

The engine verifies with ffprobe before registering. Hardsub output must have video and audio,
no separate subtitle track, and a duration matching the source.

ASS style sizes are checked against the source resolution. Oversized styles are scaled for
burned formats and the scaling is reported; 1080p sizes are not applied blindly to a 480p
source. ASS files with brackets or apostrophes are copied to `temp/` with a clean name before
the `ass=` filter.

### 6. Close with QA

```bash
vts qa --series demo --gate my-workspace
```

The gate:

- builds an inventory from the manifest, not from folder listings;
- separates `pending` (not a failure), `defects` (exit 1), and `reviews` (model queue);
- validates language by content, cue integrity, fingerprints, registry reconciliation, spelling,
  gender concordance, and waivers;
- writes JSON evidence with date, manifest hash, checks, findings, and exit code;
- reports `not-supported` for checks the target pack cannot support, without failing.

Freeze a clean baseline and detect regressions later:

```bash
vts qa --series demo --gate --freeze-baseline my-workspace
vts qa --series demo --gate my-workspace
```

A defect that is not in the baseline is reported as a `regression`, even if the total count
went down.

Waivers:

```text
<subtitle file> <cue|*> <reason>
```

```text
01_es.ass 42 deliberate source-language reference
```

Pipe-separated fields are also accepted. A waiver without a reason, or pointing to a
nonexistent file or cue, is invalid and fails the gate. A valid waiver marks the finding
`exempt` but keeps it in the report.

### 7. Remove burned-in subtitles

```bash
vts burned hydrate --series demo --key 01 my-workspace
vts burned inventory --series demo --key 01 my-workspace
vts burned calibrate --series demo --key 01 --samples 12 my-workspace
vts burned recover --series demo --key 01 my-workspace

# Mandatory continuous 10-minute section gate
vts burned render --series demo --key 01 --section my-workspace

# Full clean delivery after the gate passes
vts burned render --series demo --key 01 my-workspace
vts burned verify --series demo --key 01 my-workspace

# Explicit masking exception, only when requested
vts burned render --series demo --key 01 --opaque my-workspace
```

The default delivery is `mkv-softsub-clean`: audio is copied, video is re-encoded with documented
CRF/preset settings, and the translated subtitle is muxed as a soft track. Opaque mode masks the
region with a box; the response must name it as an exception, not as removal.

Calibration is source-specific. The section gate is bound to the source SHA-256 and the
calibration parameter digest. The full file is refused without an approved gate that covers at
least 10 continuous minutes, or the whole file when the source is shorter.

### 8. Inspect and repair the registry

```bash
vts registry show --series demo my-workspace
vts registry show my-workspace
vts registry aggregate my-workspace
```

The root `generated.md` is derived from series registries. Its entry count must equal their sum.
QA reports `registry_drift` when it does not.

---

## CLI reference

Global:

```text
vts --version
vts --help
```

### Workspace

| Command | Options | Purpose |
|---|---|---|
| `vts init [path]` | `--name`, `--target`, `--source` (repeatable), `--force` | Create `.vts/config.yaml`, `series/`, evidence, `.gitignore` |
| `vts doctor [path]` | `--json`, `--strict` | Resolve tools, packs, skills, and validate |
| `vts validate [path]` | `--json` | Schema and cross-reference validation only |

### Series and context

| Command | Options | Purpose |
|---|---|---|
| `vts series add <code>` | `--name`, `--target`, `--source`, `--delivery`, `[path]` | Create directories, manifest, ledgers, registry, thin skill |
| `vts context extract` | `--series`, `--min-hits`, `--limit`, `[path]` | Propose terms and characters |
| `vts context confirm` | `--series`, `--kind`, `--term`/`--translation`, `--name`/`--gender`, `--action`, `--category`, `--register`, `--alias`, `--evidence` | Add or promote an entry |
| `vts context reject` | `--series`, `--kind`, `--value`, `--reason`, `[path]` | Reject a proposal |
| `vts context view` | `--series`, `[path]` | Render `views/glossary.md` and `views/characters.md` |
| `vts skill render` | `--series`, `--force`, `[path]` | Regenerate the thin series skill |

### Subtitles and translation

| Command | Options | Purpose |
|---|---|---|
| `vts source` | `--series`, `--key`, `--external`, `--reference`, `--release`, `--url`, `--language`, `--mode`, `--no-import`, `--json` | Resolve local, embedded, or external subtitles; record provenance |
| `vts retime` | `--series`, `--base`, `--reference`, `--output`, `--report`, `--mode`, `--json` | Align and retime an external subtitle |
| `vts translate brief` | `--series`, `--key`, `--base`, `--out` | Build the translation work order |
| `vts translate check` | `--base`, `--target`, `--json` | Check structure, timings, tags, and untranslated text |

### Rendering and delivery

| Command | Options | Purpose |
|---|---|---|
| `vts render` | `--series`, `--key`, `--subtitle`, `--format`, `--force`, `--no-register`, `--dry-run`, `--json` | Render, verify, and register |
| `vts registry show` | `--series`, `--json`, `[path]` | List registered deliverables |
| `vts registry aggregate` | `[path]` | Rebuild the root `generated.md` |
| `vts link-skills` | `--source`, `--mode {copy,link}`, `--force` | Install shared skills into the runtime |

### QA

| Command | Options | Purpose |
|---|---|---|
| `vts qa` | `--series`, `--gate`, `--baseline`, `--freeze-baseline`, `--json` | Audit and emit evidence |

### Burned-in subtitles

| Command | Options | Purpose |
|---|---|---|
| `vts burned hydrate` | `--series`, `--key`, `--video`, `--subtitle`, `--json` | Inspect streams, duration, resolution |
| `vts burned inventory` | plus `--section-minutes` | Measure cue density and select the gate section |
| `vts burned calibrate` | plus `--samples`, `--threshold`, `--crf`, `--preset` | Derive the removal box and parameters |
| `vts burned recover` | common options | Write the recovery mask and plan |
| `vts burned render` | plus `--section`, `--opaque`, `--force`, `--no-register`, `--dry-run` | Render the gate section or full delivery |
| `vts burned verify` | plus `--rendered`, `--samples` | Compare source and rendered frames |

---

## Statuses and exit codes

### Ledger and manifest statuses

| Artifact | Values |
|---|---|
| Glossary entry | `proposed`, `confirmed`, `rejected`, `retired` |
| Character entry | `proposed`, `confirmed`, `rejected`, `retired`, `open` |
| Character gender | `m`, `f`, `mf`, `?`, `n` |
| Series | `active`, `completed` |

### QA statuses

| Status | Meaning | Fails the gate? |
|---|---|---|
| `pass` | Check ran and found no blocking issue | No |
| `fail` | Blocking defect found | Yes, exit 1 |
| `not-supported` | Pack or tool cannot support the check | No |
| `indeterminate` | Content could not be classified | No, reported as review |
| `pending` | Work remains; it is a queue | No |
| `review` | Spelling or gender candidate for the model | No |
| `exempt` | Covered by a valid waiver; still reported | No |

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Success; for QA, no blocking defects |
| `1` | Failure, invalid input, rejected retime, no usable source, or blocking QA defect |
| `130` | Interrupted (`Ctrl+C`) |

`vts source` exits 1 when no usable subtitle is resolved. `vts retime` exits 1 when the
alignment is not accepted. `vts qa` exits 1 only for defects; pending and review findings do
not fail it.

### Common finding identifiers

| Check | Meaning |
|---|---|
| `unresolved_key` | A subtitle file has no resolvable episode key |
| `duplicate_source` | More than one source subtitle for the same key |
| `duplicate_mismatch` | A declared duplicate no longer matches in size or hash |
| `missing_deliverable` | The registry declares a file that is not available |
| `regenerate` | The subtitle fingerprint changed; re-render |
| `missing_fingerprint` | Historical entry without `sub=`; complete on next render |
| `untranslated_cue` / `untranslated_overlap` | Target cue is identical or ≥80% overlapped with the source |
| `empty_cue` | Target cue has no visible text |
| `misaligned_timing` / `misaligned_structure` | Timings or cue count differ from the source |
| `language_mismatch` | Content language differs from the target |
| `registry_drift` | Root aggregate contradicts the series registries |
| `invalid_waiver` | Waiver lacks a reason or points to a missing file/cue |
| `regression` | A defect that was not in the frozen baseline |
| `spell_unavailable` | The pack requires a spelling backend that is missing |

---

## Defaults and exceptions

| Situation | Default | Exception |
|---|---|---|
| Delivery | MKV softsub, `-c copy`, labelled track | MP4 hardsub only on explicit request |
| Subtitle source | Local or embedded used as-is | External retimed against our copy; discarded if residual does not improve |
| Moved cues | Adjust the text line against the video; keep our timestamp | Never move or stretch the grid |
| Unknown gender | Neutralize with the pack's templates | Never guess, never default to masculine |
| Spelling | Deterministic candidates, then model review | `spelling: none` → `not-supported` |
| Burned-in subtitles | Temporal removal, then clean softsub | Opaque box only on explicit request |
| QA | Pending is a queue | Defects fail with exit 1 |
| Registry | `generated.md` is the only truth | The output folder is never evidence |
| Context | `contexto/` is read-only | Derived data goes to ledgers, views, evidence |

---

## Skills

Shared procedures live in `skills/<name>/SKILL.md`. They are runtime-agnostic and contain the
same rules the engine enforces.

| Skill | Responsibility |
|---|---|
| `series-onboarding` | Scaffold a series, choose languages, seed ledgers |
| `context-curation` | Extract, propose, confirm, reject, and update glossary/cast |
| `subtitle-sourcing` | Local, embedded, or external subtitles; retime against our copy |
| `subtitle-translation` | Glossary-driven translation; preserve structure and tags |
| `subtitle-render` | MKV softsub default; hardsub and opaque as explicit exceptions |
| `delivery-registry` | Registry entries, fingerprints, typed decisions, root aggregate |
| `subtitle-qa` | Inventory, integrity, language, spelling, gender, waivers, baseline |
| `burned-subtitle-removal` | Calibration, section gate, clean delivery, opaque exception |

Per-series skills (for example `demo-translation`) are thin: they point to shared procedures and
series data. Regenerating one is safe and loses no state.

---

## Example workspace

[examples/demo-workspace](examples/demo-workspace) is a text-only workspace:

- valid `.vts/config.yaml` and manifest;
- one source SRT and one target ASS;
- confirmed glossary and cast entries;
- an empty registry and empty root aggregate;
- no video, audio, or third-party subtitle.

Try it:

```bash
vts validate examples/demo-workspace
vts qa --series demo examples/demo-workspace
vts translate brief --series demo --key 01 examples/demo-workspace
```

`qa` exits 0 with one pending `render` item: the target subtitle exists, but no media or
delivery is shipped. To render, put your own `01.mkv` in `series/demo/Original/`.

---

## Testing and CI

```bash
pip install -e ".[dev]"
pytest
ruff check engine tests
vts validate examples/demo-workspace
vts qa --series demo examples/demo-workspace
```

The suite uses synthetic fixtures only: small subtitle documents, fabricated frames for
calibration/removal classification, and mocked ffmpeg calls where needed. It does not depend on
a real corpus or copyrighted media.

CI runs lint, bytecode compilation, the test suite, schema validation, the example gate, and a
check that `aspec/` stays git-ignored, on both Windows and Linux.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `vts: command not found` | Package not installed or venv not active | `pip install -e .` or use `PYTHONPATH=engine python -m vts` |
| `ffmpeg not found` | Tool missing from config/`PATH`/portable folder | Run `vts doctor`; set `tools.ffmpeg` or install ffmpeg |
| `no language pack for target` | Target code has no pack | Create `languages/<code>.yaml` and validate |
| `no workspace found` | Command run outside a workspace | Pass the workspace path or run from inside it |
| External subtitle discarded | Retiming did not lower the residual | Keep it as glossary material or find a better source |
| `no reference track` | No embedded text track and no `--reference` | Provide a reference subtitle or video |
| `regenerate` pending | Target subtitle changed after rendering | `vts render --force`, then re-run QA |
| `registry_drift` defect | Root aggregate is stale or edited | `vts registry aggregate`, then re-run QA |
| `invalid_waiver` defect | Missing reason, file, or cue | Fix the waiver file format |
| `spelling not-supported` | Pack declares no backend or binary is missing | Expected; review in context, or install the backend |
| `spell_unavailable` defect | Pack requires a backend that is absent | Install it or set `require_available: false` |
| Hardsub fails on ASS path | Brackets/apostrophes in the path | The engine copies to `temp/`; ensure `temp/` is writable |
| ASS styles look wrong on 480p | 1080p styles applied to a small source | The engine scales burned formats; use source/series sizes for softsub |
| `section gate not found` | Full burned render attempted before the gate | Run `vts burned render --section` first |
| `section gate ... different calibration` | Recalibrated after gating | Re-run the section gate |
| `section did not show real removal` | Calibration is wrong or the result is only masked | Adjust box/threshold and retry the section |
| Windows `--mode link` fails | Symlink/junction not permitted | Use `vts link-skills --mode copy` |
| `doctor` warns about runtime skills | Skills not installed in the runtime | `vts link-skills` |
| QA passes with pending items | Pending is a queue, not a defect | Render/translate the pending keys, then re-run |

---

## Limitations and out of scope

- **No machine translation.** The engine never translates; the model does.
- **No automatic ledger promotion.** Confirmation is an explicit user action.
- **No automatic gender assignment.** Unknown gender stays `?` and is neutralized.
- **No bundled media or third-party subtitles.** Examples are text-only.
- **No GUI or hosted service.**
- **No subtitle download automation.** External search is performed by the agent under user
  authorization; provenance is recorded.
- **No network access required by the engine.**
- **Language detection is stopword-based.** Without stopwords, it reports `indeterminate`
  instead of guessing.
- **Spelling needs a backend.** Without one, it degrades to model review and says so.
- **Burned-in removal is sensitive to the source.** It is mitigated with per-source calibration
  and the 10-minute section gate, not with series-specific parameters.

---

## Documentation

- [docs/architecture.md](docs/architecture.md) — layers, schemas, pipeline, invariants.
- [docs/installation.md](docs/installation.md) — CLI vs manual install, ffmpeg resolution,
  Windows/Linux matrix.
- [docs/language-packs.md](docs/language-packs.md) — pack contract, capabilities, detection,
  spelling, gender.
- [docs/versioning.md](docs/versioning.md) — schema versions, compatibility, migrations.
- [docs/roadmap.md](docs/roadmap.md) — phases and exit criteria.
- [skills/README.md](skills/README.md) — skill authoring rules.

## License

MIT. No media or third-party subtitles are distributed with this repository.
