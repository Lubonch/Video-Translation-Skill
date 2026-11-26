---
name: subtitle-qa
description: Use when closing a batch or checking a delivered episode. Runs the inventory-driven gate, separates pending work from defects, reviews spelling and gender candidates, validates waivers, and emits JSON evidence.
---

# Subtitle QA

## Overview

The gate is the only accepted proof that a batch is complete. It audits the series against
its manifest, the registry, and the target language pack. Pending work is a queue; defects
fail the gate. Every run can emit JSON evidence with the date, the manifest used, and the exit
code.

## When to Use

- Before declaring an episode, season, or series complete.
- After correcting a subtitle or re-rendering a delivery.
- Before archiving or handing work to someone else.

## Process

1. Run the gate:

   ```bash
   vts qa --series <code> --gate <workspace>
   ```

   Exit 0 means no blocking defects. Pending items do not fail the gate.

2. Read the summary:
   - `pending` — translate, render, regenerate, or missing fingerprint;
   - `defects` — unverifiable deliveries, untranslated or empty cues, broken structure,
     wrong language, registry drift, invalid waivers, regressions;
   - `reviews` — spelling and gender candidates for the model;
   - `exempt` — findings covered by a valid waiver, still reported.

3. Cite the evidence file. A completion claim without a green run and its
   `.vts/evidence/qa-<code>-<timestamp>.json` is not valid.

4. Freeze a baseline once a batch is clean:

   ```bash
   vts qa --series <code> --gate --freeze-baseline <workspace>
   ```

   Later runs compare against it. A new defect is reported as a regression even if the total
   count went down.

5. After correcting a subtitle, re-render and re-audit. The old fingerprint no longer
   matches; the inventory marks the delivery `regenerate` until it is replaced.

## What Each Check Does

| Check | Behavior |
|---|---|
| inventory | keys, duplicates, deferrals, non-deliverables, coverage, fingerprints |
| registry | root aggregate equals the series registries |
| language | classifies by content, not by filename suffix |
| integrity | cue count, timings, empty cues, identical or ≥80% overlapped cues |
| spelling | hunspell/aspell candidates, then model review; `not-supported` when absent |
| gender_concordance | cross-checks `characters.yaml`; findings are review items |
| waivers | mandatory reason, existing file and cue; invalid waivers fail |
| baseline | new defects are regressions |

`not-supported` never fails the gate. It is reported so nobody mistakes a skipped check for a
pass.

## Waivers

Format, one per line:

```text
<subtitle file> <cue|*> <reason>
```

`01_es.ass 42 deliberate source-language reference` is valid.
`01_es.ass 42` is invalid: no reason. A waiver pointing to a nonexistent file or cue fails the
gate. An exempt finding stays in the report.

## Rules

- Never scan `Generados/` to decide completeness; the registry and the gate decide.
- Never mark a check as passed by hand. Run the gate and cite the evidence.
- A green gate with `not-supported` spelling is valid; say that spelling was reviewed in
  context by the model.
- Do not delete a finding because it is inconvenient; fix it or waive it with a reason.
- Parity between two files is not evidence of completeness.

## Common Mistakes

| Mistake | Correct behavior |
|---|---|
| "Everything is done" without a gate run | Run `vts qa --gate` and cite the JSON |
| Treating pending episodes as failures | Pending is a queue; defects fail |
| Accepting a spelling suggestion automatically | Review it in context first |
| Using a waiver without a reason | Provide file, cue, and reason |
| Fixing a subtitle without re-rendering | Re-render; the fingerprint marks `regenerate` |
