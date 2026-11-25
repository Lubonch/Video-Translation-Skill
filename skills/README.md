# Skills

Shared, runtime-agnostic skills live here. Each skill is a directory with a `SKILL.md`.

Planned skills (see `docs/architecture.md` §10 and `docs/roadmap.md`):

| Skill | Phase | Responsibility |
|---|---|---|
| `series-onboarding` | 1 | Scaffold a series, ask for languages, seed ledgers |
| `context-curation` | 1 | Extract, propose, confirm, update glossary and cast |
| `subtitle-sourcing` | 2 | Local, embedded, or web subtitles; retime against our copy |
| `subtitle-translation` | 2 | Glossary-driven translation; preserve tags and timing |
| `subtitle-render` | 2 | MKV softsub default; hardsub or opaque as explicit exceptions |
| `delivery-registry` | 2 | Registry entries with subtitle fingerprint |
| `subtitle-qa` | 3 | Spelling, agreement, integrity, gate and evidence |
| `burned-subtitle-removal` | 4 | Remove burned-in subtitles; calibration and section gate |
| `language-pack-authoring` | 5 | Add a language without touching Python |

Rules for authors:

- Procedures live here once. Per-series skills point to these; they never copy them.
- Declare checks by capability, not by language. Language-specific behavior belongs in
  `languages/<code>.yaml`.
- No machine translation. The model translates; the engine only measures and renders.
- No undocumented filesystem assumptions: paths come from `series.yaml`.
