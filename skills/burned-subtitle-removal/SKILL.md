---
name: burned-subtitle-removal
description: Use when the source video already has subtitles burned into the image. Removes them by default, calibrates per source, requires a validated 10-minute section before the full file, and can mask with an opaque box only on explicit request.
---

# Burned Subtitle Removal

## Overview

Removes subtitle text that is part of the picture. The default delivery is
`mkv-softsub-clean`: the original audio is copied, the video is re-encoded with documented
settings, and the translated ASS is muxed as a soft subtitle. Masking with an opaque box is an
explicit exception (`mp4-hardsub-opaque`).

## When to Use

- The image itself contains subtitles and no clean source exists.
- The user asks for a clean video plus translated soft subtitles.

## Safety Rules

1. **Calibrate per source.** Parameters come from measurement, never from a series name.
2. **Gate the full file.** A continuous 10-minute section must render and pass verification
   before the whole file is processed.
3. **Verify removal.** The report must say whether text was removed or only masked.
4. **Opaque mode is an exception.** Ask first and state it in the response.

## Process

1. Inspect the source:

   ```bash
   vts burned hydrate --series <code> --key <key> <workspace>
   ```

   Confirms duration, resolution, audio, subtitle streams, and the source subtitle used for
   cue timings.

2. Select and measure the section by cue density and background classes:

   ```bash
   vts burned inventory --series <code> --key <key> <workspace>
   ```

3. Calibrate the text box from sampled cue and clean frames:

   ```bash
   vts burned calibrate --series <code> --key <key> --samples 12 <workspace>
   ```

   Saves the box, CRF, preset, threshold, and the source hash in `.vts/evidence/`.

4. Materialize the recovery mask and plan:

   ```bash
   vts burned recover --series <code> --key <key> <workspace>
   ```

5. Render and verify the gate section:

   ```bash
   vts burned render --series <code> --key <key> --section <workspace>
   ```

   If the section fails, do not process the full file. Adjust calibration and repeat.

6. Render the full delivery:

   ```bash
   vts burned render --series <code> --key <key> <workspace>
   ```

   The command refuses to run without an approved gate that matches the source hash and the
   exact calibration parameters. Output is `mkv-softsub-clean`, verified with ffprobe and
   registered.

7. Verify the final result:

   ```bash
   vts burned verify --series <code> --key <key> <workspace>
   ```

   The report distinguishes `removed` from `masked`; a masked result is not a removal.

8. Opaque exception, only when explicitly requested:

   ```bash
   vts burned render --series <code> --key <key> --opaque <workspace>
   ```

   State that the text is masked, not removed.

## Rules

- No series-name conditionals. Every source is recalibrated.
- Never reuse parameters across sources; the source hash must match.
- Never skip the 10-minute gate. A short source uses the whole file as the section.
- Video is re-encoded for clean output; audio is copied. Cite the CRF/preset in the response.
- Keep before/after evidence and the calibration parameters under `.vts/evidence/`.

## Common Mistakes

| Mistake | Correct behavior |
|---|---|
| Running the full file to "see if it works" | Render the section gate first |
| Copying parameters from another season | Recalibrate; parameters are source-specific |
| Calling a black box "removal" | Masking is an exception and must be named |
| Dropping audio quality | Copy audio; re-encode only video |
| Editing the box by eye without evidence | Calibrate from sampled frames and record it |
