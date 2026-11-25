---
name: context-curation
description: Use when building or updating the series context ledger (terms, names, characters, gender evidence) from source subtitles and user-provided reference material, or when confirming/rejecting proposed entries.
---

# Context Curation

## Overview

The context ledger is the accumulated knowledge that keeps translations consistent: terms,
proper names, characters, gender evidence, and register. It grows while the series is
translated and it is the authoritative vocabulary for later work.

Two YAML files hold the data:

- `series/<code>/glossary.yaml` — terms, names, attack calls, signs, songs.
- `series/<code>/characters.yaml` — cast, aliases, gender, evidence, register.

Markdown views are generated for review. They are never the source of truth.

## When to Use

- After onboarding a series, to review the first proposals.
- When a new term or character appears during translation.
- When the user provides cast information, official names, or a `contexto/` directory.
- Before QA, so agreement checks have evidence to work with.

## Entry Lifecycle

```text
proposed ──confirm──▶ confirmed ──reject──▶ rejected
    │                     │
    └──────reject─────────┴──▶ retired (no longer used)

unknown gender ──▶ status: open, gender: "?"
```

| Status | Meaning | Enforced |
|---|---|---|
| `proposed` | Detected, not reviewed | No |
| `confirmed` | Reviewed with evidence | Yes |
| `open` | Known character, gender unknown | Yes (neutralize) |
| `rejected` | Considered and discarded | No |
| `retired` | Was valid, no longer used | No |

Rules:

- The engine never promotes an entry. Promotion is an explicit `confirm`.
- Every confirmed entry needs evidence: `file:line`, a URL, or `user-confirmation`.
- Replacing a confirmed value appends a new entry with `supersedes`. History is never lost.
- A previous target-language translation is **never** evidence of gender.

## Extract proposals

```bash
vts context extract --series <code> --min-hits 2 <workspace>
```

The extractor reads source subtitles (`.ass`, `.ssa`, `.srt`, `.vtt`), finds recurring
capitalized sequences and all-caps terms, and writes them as `proposed`.

How it decides, and where it stops:

- It splits cues on clause punctuation, so adjacent names across sentences do not merge.
- It drops stopwords from the source language packs and tokens that also appear lowercase
  elsewhere in the corpus.
- It proposes only; classification between character and term is a heuristic.
- It needs capitalization. Scripts without case (Japanese, Chinese) produce no candidates:
  enter those entries manually with `confirm`.
- Names appearing once per series need `--min-hits 1`; recurring minor characters may need
  review to avoid noise.

Re-running extraction is safe: known entries (including `rejected`) are not re-proposed.

## Confirm a term

```bash
vts context confirm --series <code> --kind term \
  --term "Nightmare" --translation "Nightmare" --action keep --category term \
  --evidence "ep24.srt:118" <workspace>
```

- `--action`: `keep`, `translate`, `transliterate`.
- `--category`: `name`, `term`, `move`, `sign`, `song`, `other`.
- Confirming a term requires a non-empty translation.
- Changing an already confirmed translation appends a `supersedes` entry.

## Confirm a character

```bash
vts context confirm --series <code> --kind character \
  --name "Minami" --gender f \
  --evidence "ep39.srt:31 — «Señorita Minami»" --register informal <workspace>
```

- `--gender`: `m`, `f`, `mf`, `?`, `n`.
- Known gender requires real evidence.
- Unknown gender is stored as `status: open` with `gender: "?"`. The translation must
  neutralize, not guess.
- `--register` captures formality (`formal`, `informal`, `neutral`) when the target language
  distinguishes it.

Evidence priority for gender: official cast, explicit user confirmation, source subtitle
markers, reference subtitles in a language that marks gender. Roles are not evidence.

## Reject a proposal

```bash
vts context reject --series <code> --kind term --value "KAIZU" \
  --reason "typo of KAIJU" <workspace>
```

Rejection requires the entry to exist and a reason. Rejected entries are kept for history and
are not re-proposed.

## Render the views

```bash
vts context view --series <code> <workspace>
```

Writes `series/<code>/views/glossary.md` and `views/characters.md`, including the unknown-gender
list and the target pack's neutralization guidance.

## Rules

- Never write inside `contexto/`. It is user input, read-only.
- Never confirm without evidence, and never invent evidence.
- Never use the masculine as a default for an unknown character.
- Never copy agreement from a previous translation; verify against the sources above.
- The ledger is machine-owned: the engine rewrites it and does not preserve comments.
- Validate after a batch:

```bash
vts validate <workspace>
```

Curation is done when the ledger validates and every entry used by the next episode is
confirmed or deliberately open.
