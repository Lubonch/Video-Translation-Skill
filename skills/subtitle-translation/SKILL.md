---
name: subtitle-translation
description: Use when translating a sourced subtitle into the target language. Enforces the confirmed glossary, preserves cue structure and tags, and records new terminology without promoting it.
---

# Subtitle Translation

## Overview

The model translates; the engine prepares the work order and checks the result. Translation
uses only confirmed context, preserves the base file's structure, and appends new terms as
proposals instead of deciding them silently.

## When to Use

- A base subtitle is sourced and context has been reviewed.
- A batch of episodes needs consistent terminology.
- A translation must be checked for cue integrity before rendering.

## Preconditions

- Base subtitle in `Subtitulos/Originales/` for the key. Source it first if missing.
- Target language pack exists.
- Glossary and cast ledgers reviewed with `context-curation`.

## Process

1. Build the translation work order:

   ```bash
   vts translate brief --series <code> --key <key> --out .vts/cache/<code>-<key>.brief.json <workspace>
   ```

   The brief contains confirmed terms, the cast, unknown genders with neutralization
   guidance, and every cue with its timing and raw text.

2. Translate cue by cue with the model. Apply:
   - `keep`: leave the term as-is.
   - `translate`: use the confirmed translation.
   - `transliterate`: use the confirmed transliteration.
   - Proposed terms: do not force them as decided; report them for confirmation.

3. Preserve the base exactly:
   - same cue count, order, start and end times;
   - same styles and actor fields;
   - override blocks such as `{\fad(166,0)\pos(960,450)}` untouched;
   - only visible text changes.

4. Write the target subtitle to the manifest's `delivery.subtitle_name` path in
   `Subtitulos/Generados/`.

5. Check the structure deterministically:

   ```bash
   vts translate check --base <base> --target <target> <workspace>
   ```

   Fix every reported issue before rendering.

6. Record discoveries:
   - new term or name → append to `glossary.yaml` as `proposed` with evidence
     `archivo:línea`;
   - gender evidence → append to `characters.yaml` with the same evidence format;
   - deliberate source-language exception → record file, cue, and reason.

## Rules

- No machine translation, no bulk replacement scripts. The model translates in context.
- Only `confirmed` glossary and cast entries are authoritative.
- Unknown gender is neutralized using the target pack's templates. Never default to
  masculine.
- A previous translation in the target language is terminology and tone memory, never gender
  evidence.
- Do not add, remove, merge, or split cues unless the user explicitly asks.
- Do not promote any ledger entry; confirmation is an explicit user action.

## Common Mistakes

| Mistake | Correct behavior |
|---|---|
| Translating with a script or MT engine | Translate with the model, cue by cue |
| "Fixing" a cue by merging two lines | Keep the grid; adjust text within the cue |
| Dropping ASS override tags | Preserve them; translate visible text only |
| Promoting a proposed term mid-episode | Append a proposal and ask for confirmation |
| Guessing gender from a role or prior translation | Neutralize and mark `?` |
