---
name: series-onboarding
description: Use when starting a new series, movie, or collection in a translation workspace. Creates the series directory, manifest, empty context ledgers, delivery registry, and the thin per-series skill.
---

# Series Onboarding

## Overview

Onboards one series without translating anything. The result is a valid workspace that the
rest of the pipeline can use: folders, manifest, empty ledgers, registry, and a thin skill
that points to the shared procedures.

The engine is deterministic for this stage. No model judgment is needed except choosing the
series name, languages, and delivery format.

## When to Use

- The user wants to translate a new series, movie, or stage play.
- A manifest does not exist for the material.
- An existing series needs its folders or skill regenerated.

## Preconditions

- A workspace exists. If not, initialize one:

```bash
vts init <workspace> --name "<Workspace Name>" --target <language>
```

- The target language has a pack in `languages/`. If it does not, stop and create the pack
  first (`language-pack-authoring`). Do not invent a target code.

## Process

1. **Check the workspace.**

   ```bash
   vts doctor <workspace>
   ```

   Fix errors before creating a series. Warnings about ffmpeg are acceptable until rendering.

2. **Ask only what cannot be derived.** Series code and display name; source and target
   languages; delivery format; whether the user already has a `contexto/` directory.
   Everything else has a default in the manifest.

3. **Create the series.**

   ```bash
   vts series add <code> --name "<Series Name>" --target <lang> \
     --source <source> --delivery mkv-softsub <workspace>
   ```

   This creates `series/<code>/` with the media folders, `series.yaml`, empty
   `glossary.yaml` and `characters.yaml`, `generated.md`, and the thin skill at
   `<runtime.skills_dir>/<code>-translation/SKILL.md`.

4. **Place the inputs.**
   - Source videos in `Original/`.
   - Source subtitles in `Subtitulos/Originales/`.
   - Reference material in `contexto/` only if the user already has it. It is read-only.

5. **Seed the context.**

   ```bash
   vts context extract --series <code> <workspace>
   vts context view --series <code> <workspace>
   ```

   Extraction produces proposals, never confirmed entries. Review them with
   `context-curation`.

6. **Validate.**

   ```bash
   vts validate <workspace>
   ```

   The series is onboarded when validation passes and the user has reviewed the proposals.

## Rules

- Do not translate during onboarding. No target subtitle is produced here.
- Do not write inside `contexto/`. Anything derived goes to the series state.
- Do not create a series before its target language pack exists.
- Do not hand-edit the generated skill; regenerate it with
  `vts skill render --series <code> --force`.
- One series directory per code. Codes are stable; renaming one is a migration, not an edit.

## Common Mistakes

| Mistake | Correct behavior |
|---|---|
| Creating a series with a target that has no pack | Create the pack first, or choose a supported language |
| Writing glossaries inside `contexto/` | Write to `glossary.yaml` / `characters.yaml` |
| Copying the full pipeline into the series skill | Keep it thin; procedures live in shared skills |
| Promising the series is complete | Onboarding creates state, not deliverables |
