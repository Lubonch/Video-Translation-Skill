# Language packs

A language pack is a YAML file in `languages/<code>.yaml`. It declares what the engine may
check for that language. Adding a language must not require Python changes.

Start from [languages/_template.yaml](../languages/_template.yaml) and copy
[languages/es.yaml](../languages/es.yaml) as a target-side reference.

## Contract

```yaml
schema: 1
code: es
name: Spanish
script: latin
roles: [target, source]

grammatical_gender: true

checks:
  spelling: hunspell        # hunspell | aspell | none
  punctuation: true
  gender_concordance: true
  residual_source: true

detection:
  stopwords: [el, la, de, que, ...]
  min_tokens: 3
  min_hits: 2

spellcheck:
  backend: hunspell
  dictionary: es_ES
  require_available: false

punctuation:
  opening_question: "¿"
  opening_exclamation: "¡"

gender:
  values: [m, f, mf, "?", n]
  neutralization_templates:
    - from: "estoy agotado|estoy agotada"
      to: "se me nota el cansancio"
  guidance:
    - "Rewrite the line so it needs no agreement."

style:
  honorifics: [Sr., Sra.]
  notes: Free-form guidance for the model.
```

Required: `schema`, `code`, `name`, `script`, `roles`, `checks`, `detection`, `spellcheck`.
`code` must match the file name. `vts validate` and `vts doctor` enforce the structure.

## Capabilities, not languages

Nothing in the engine says "Spanish" or "English". Behavior comes from the pack:

| Need | Pack field | Without it |
|---|---|---|
| Language detection | `detection.stopwords` | Classification reports `indeterminate` |
| Spelling | `checks.spelling` + `spellcheck` | Reports `not-supported`; model reviews |
| Gender agreement | `grammatical_gender` + `checks.gender_concordance` | Check is `not-supported` |
| Punctuation review | `checks.punctuation` + `punctuation` | Skipped explicitly |
| Neutralization | `gender.neutralization_templates` | Guidance only; never guess |

`not-supported` never fails the gate. It is visible in the evidence so a skipped check is not
mistaken for a pass.

## Adding a language

1. Copy `languages/_template.yaml` to `languages/<code>.yaml`.
2. Fill `code`, `name`, `script`, and `roles`.
3. Add stopwords. Use the most frequent function words; at least 30 is a useful start.
   Set `min_tokens` and `min_hits` so short cues do not produce false positives.
4. Declare checks honestly:
   - no dictionary → `checks.spelling: none`, `spellcheck.backend: none`;
   - no grammatical gender → `grammatical_gender: false`, `checks.gender_concordance: false`.
5. Optional: add neutralization templates for unknown gender. Pair masculine and feminine
   forms as `from: "form_a|form_b"` so the engine can label each variant.
6. Validate:

   ```bash
   vts validate my-workspace
   vts doctor my-workspace
   ```

7. Create a series with the new target and run a small fixture episode through `source`,
   `translate`, `render`, and `qa`.

No Python edits. If a pack needs a capability the engine does not implement, report it rather
than faking support.

## Detection rules

- Classification uses content, never the filename suffix.
- Cues shorter than `min_tokens` do not vote.
- A language is chosen only when it reaches `min_hits` and beats the runner-up; ties and weak
  ratios report `indeterminate`.
- A misleading suffix (for example, a file ending in `_es` with English text) is reported as a
  language mismatch.

## Spelling without a dictionary

`checks.spelling: none` is valid. QA reports `not-supported`, and the model reviews the text
in context. If the pack sets `spellcheck.require_available: true` and the backend is missing,
the gate fails with `spell_unavailable`: the pack promised a deterministic check it cannot
provide.

## Gender and neutralization

- `gender: "?"` with `status: open` means unknown. Translate with a neutral construction.
- A previous target-language translation is terminology memory, never gender evidence.
- Concordance findings are a review queue, not automatic defects. The model decides in
  context.

## Sharing a pack

- Keep packs data-only; no scripts.
- Do not encode series names or copyrighted term lists.
- Version breaking changes as described in [versioning.md](versioning.md).
- Run the example workspace and `pytest` before publishing.
