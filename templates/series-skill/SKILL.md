---
name: {{code}}-translation
description: Use when translating or reviewing subtitles for {{name}}. Loads series data and shared pipeline skills; does not restate procedures.
---

# {{name}} — Translation

This skill is generated. It is a thin pointer: procedures live in the shared skills, and
series knowledge lives in the YAML ledgers. Regenerating it must be safe.

## Series

- **Code:** `{{code}}`
- **Languages:** source `{{source}}` → target `{{target}}`
- **Delivery:** `{{delivery}}`
- **Subtitle name:** `{{subtitle_name}}`
- **Video name:** `{{video_name}}`

## Series data

| Artifact | Path |
|---|---|
| Manifest | `series/{{code}}/series.yaml` |
| Glossary | `series/{{code}}/glossary.yaml` |
| Characters | `series/{{code}}/characters.yaml` |
| Registry | `series/{{code}}/generated.md` |
| User context (read-only) | `series/{{code}}/contexto/` |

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

{{exceptions}}

## Closing

The only accepted evidence of completeness is a passing gate:

```bash
vts qa --series {{code}} --gate
```

Cite the evidence JSON path, date, and exit code. Pending work is a queue, not a failure;
defects are failures.
