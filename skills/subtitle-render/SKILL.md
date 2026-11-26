---
name: subtitle-render
description: Use when a translated subtitle must be delivered with its video. Renders MKV softsub by default, hardsub only on explicit request, verifies the output with ffprobe, and registers the delivery.
---

# Subtitle Render

## Overview

Turns a translated subtitle plus our video into a verified deliverable. The default is an MKV
softsub that copies video and audio streams and adds a properly labelled subtitle track.

## When to Use

- A translated subtitle passed `vts translate check`.
- An existing delivery must be regenerated after a subtitle correction.
- The user explicitly requests a hardsub MP4 or an opaque-box exception.

## Process

1. Render with the manifest default (`mkv-softsub`):

   ```bash
   vts render --series <code> --key <key> <workspace>
   ```

   This copies video and audio (`-c copy`), muxes the target subtitle, sets
   `language=<target>` and a readable `title`, verifies the result with ffprobe, then writes
   the registry entry with its `sub=<sha8>` fingerprint.

2. Re-render after a correction:

   ```bash
   vts render --series <code> --key <key> --force <workspace>
   ```

   The fingerprint changes; the old entry is replaced, not duplicated.

3. Hardsub, only when the user asks for that episode:

   ```bash
   vts render --series <code> --key <key> --format mp4-hardsub <workspace>
   ```

   Say explicitly that it is an exception. Use `ass=` with documented CRF/preset settings.
   ASS paths with brackets or apostrophes are copied to `temp/` with a clean name first.

4. Series exception: if the manifest declares another `delivery.format`, it applies only to
   that series. Do not change the default for the rest.

5. Style sizes: check the styles against the source resolution. For 720×480 or another small
   source, keep source or series sizes; never apply 1080p sizes blindly. The engine scales
   oversized ASS styles for burned formats and reports it.

6. Verify before claiming success:
   - softsub: video, audio, and a subtitle track in the target language;
   - hardsub: video and audio, no separate subtitle track, duration matches the source.

## Rules

- Never register a delivery that has not passed ffprobe verification.
- Never scan `Generados/` to decide what exists; the registry answers that.
- MKV softsub is the default. MP4 hardsub and opaque boxes are explicit exceptions.
- A corrected subtitle invalidates the delivery: re-render and re-register; do not patch the
  video by hand.
- Do not move or rename the output after registering it.

## Common Mistakes

| Mistake | Correct behavior |
|---|---|
| Rendering MP4 hardsub by habit | Use MKV softsub unless asked |
| Recompressing video and audio for softsub | Use `-c copy` |
| Passing an ASS with `[` or `'` directly to `ass=` | Copy it to `temp/` with a clean name |
| Applying 1080p font sizes to a 480p source | Use source/series sizes or let the engine scale |
| Editing `generated.md` by hand | Let `vts render` register, or use `vts registry aggregate` |
