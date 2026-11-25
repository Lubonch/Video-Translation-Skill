# Language packs

A language pack declares what the engine can check for one language. Packs are data:
adding a language never requires Python changes.

## Files

- `en.yaml` — reference source pack (detection, residual checking).
- `es.yaml` — reference target pack (detection, spelling, punctuation, agreement).
- `_template.yaml` — annotated starting point for new languages.

## Contract

See `docs/architecture.md` §7. The important rule is **declare only what you support**:

| Field | If unsupported |
|---|---|
| `checks.spelling: none` | Spell stage reports `not-supported`; gate does not fail |
| `detection.stopwords: []` | Language by content reports `indeterminate` |
| `grammatical_gender: false` | Agreement checks are skipped explicitly |
| `punctuation: false` | Punctuation checks are skipped explicitly |

A skipped check is never a pass. It is recorded as `not-supported` with the pack code.

## Adding a language

1. Copy `_template.yaml` to `<code>.yaml`.
2. Set `code`, `name`, `script`, and `roles`.
3. Fill `detection.stopwords` with high-frequency function words (aim for 60–120).
4. Set `checks` and `spellcheck` according to what you can really verify.
5. If the language marks grammatical gender, set `grammatical_gender: true` and add
   neutralization templates.
6. Run `vts doctor` to validate the pack.
7. Add a short note to this file describing known limitations.

## Notes

- Language is always classified by content. File suffixes such as `_es` prove nothing.
- Detection thresholds (`min_tokens`, `min_hits`) exist because short cues are unreliable.
- For scripts without word spacing (e.g. Japanese, Chinese), `detection` should stay
  empty unless you provide a tokenizer-backed strategy; spelling should be `none`.
