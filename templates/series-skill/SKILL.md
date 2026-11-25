---
name: <code>-translation
description: Use when translating or reviewing subtitles for <Series Name>. Loads series data and shared pipeline skills; does not restate procedures.
---

# <Series Name> — Translation

This skill is generated. It is a thin pointer: procedures live in the shared skills, and
series knowledge lives in the YAML ledgers. Regenerating it must be safe.

## Series

- **Code:** `<code>`
- **Languages:** source `<source | auto>` → target `<target>`
- **Delivery:** `<mkv-softsub | mp4-hardsub | mkv-softsub-clean | mp4-hardsub-opaque>`
- **Subtitle name:** `<template>`
- **Video name:** `<template>`

## Series data

| Artifact | Path |
|---|---|
| Manifest | `series/<code>/series.yaml` |
| Glossary | `series/<code>/glossary.yaml` |
| Characters | `series/<code>/characters.yaml` |
| Registry | `series/<code>/generated.md` |
| User context (read-only) | `series/<code>/contexto/` |

Read the ledgers before translating. Only `status: confirmed` entries are enforced.
Open gender (`?`) means neutralize the line; never guess.

## Shared skills

| Stage | Skill |
|---|---|
| Onboarding | `series-onboarding` |
| Context | `context-curation` |
| Source resolution | `subtitle-sourcing` |
| Translation | `subtitle-translation` |
| QA and gate | `subtitle-qa` |
| Render | `subtitle-render` |
| Burned-in removal | `burned-subtitle-removal` |
| Registry | `delivery-registry` |

## Series exceptions

<!-- Only what differs from the shared defaults. Examples:
- Source is 720x480; do not apply 1080p font sizes.
- Episode 32 is split into 32A and 32B (see key map in series.yaml).
- Signs use per-letter color tags; preserve them.
-->

- None.

## Closing

The only accepted evidence of completeness is a passing gate:

```bash
vts qa --series <code> --gate
```

Cite the evidence JSON path, date, and exit code. Pending work is a queue, not a failure;
defects are failures.
