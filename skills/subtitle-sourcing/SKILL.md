---
name: subtitle-sourcing
description: Use when an episode needs its base subtitle resolved before translation. Chooses local, embedded, or external subtitles, retimes external text against our own copy, and records provenance.
---

# Subtitle Sourcing

## Overview

Produces one trustworthy base subtitle per episode. The timing grid always comes from our
own copy; an external file contributes text only after it is aligned and retimed.

## When to Use

- An episode has no subtitle in `Subtitulos/Originales/`.
- A downloaded subtitle must be checked against our video before use.
- An embedded track may contain a better source or the correct reference timings.

## Decision Order

1. **Local subtitle** in `Subtitulos/Originales/` with the resolved episode key.
   Use as-is: its timings already belong to this copy. Do not retime.
2. **Embedded text track** in `Original/<episode>`. Extract it, classify it by content, and
   use it as-is.
3. **External subtitle**. Retime it against the embedded track of our copy. If the reference
   is bitmap-only (PGS, VobSub), use its timings as the grid and the external text as text.
4. **No subtitle**. Say so, resolve the batch from audio or another source, and record the
   decision in the registry's `No entregable` or `Diferidos` section.

## Process

1. Resolve and record:

   ```bash
   vts source --series <code> --key <key> <workspace>
   ```

   The command writes `.vts/evidence/sourcing-<code>-<key>.json`.

2. Import an external file with provenance:

   ```bash
   vts source --series <code> --key <key> \
     --external <path> --reference <subtitle-or-video> \
     --release "<release name>" --url "<url>" <workspace>
   ```

3. Read the retime report. The external file is imported only when the median residual goes
   down. If it does not, the file is discarded as a text base and may be kept only as
   glossary material.

4. For a cue that is still outside tolerance, correct it line by line against the video.
   Keep our timestamp; never move or stretch the grid to make an external cue fit.

## Rules

- The external subtitle never provides definitive timings.
- Discard means discard as a base; record why in the evidence file.
- A local or embedded subtitle is never retimed.
- Classify language by content, not by the file suffix. A suffix that contradicts the content
  is reported as a lie.
- One base subtitle per key. If two candidates compete, keep one and document the choice.

## Common Mistakes

| Mistake | Correct behavior |
|---|---|
| Retiming an embedded or local track | Translate it as-is |
| Trusting `_en` in a filename | Classify by content |
| Keeping a badly aligned file "because it is the only one" | Discard it as a base and resolve from audio |
| Editing timings to force a cue to fit | Adjust the text line against the video |
| Using a previous translation as timing evidence | It is terminology memory only |
