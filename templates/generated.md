# Delivery registry — instance template.
# Copy to series/<code>/generated.md.
#
# This file, and only this file, answers "what was generated".
# Never scan Generados/ to infer state: deliveries are moved out after generation.
#
# Entry format:
#
#   - <filename> <!-- sub=<sha256(subtitle)[:8] -->
#
# Example (real entries are plain lines, not fenced):
#
# ```text
# - [TRM] Episode 01.mkv <!-- sub=3f9ac21b -->
# ```
#
# Rules:
# - Write an entry only after verifying the file exists and has the expected tracks.
# - Correcting a subtitle invalidates its delivery: the fingerprint changes and the
#   next gate run marks it `regenerate`.
# - Decisions that change pending work belong in the typed sections below.

# <Series Name>

## Entregables

<!-- Add one line per verified delivery, in the format shown above. -->

## Diferidos

<!-- Format: - <filename> — <reason> (decision date) -->

## Duplicados

<!-- Format: - <derived key> -> <base key> — identity verified by size and hash -->

## No entregable

<!-- Format: - <filename> — <reason> -->

## Notas

- Subtitle fingerprint: `sub=` is `sha256(<target subtitle>)[:8]`.
- An entry without `sub=` is reported as `missing_fingerprint`; it is completed the next
  time the episode is re-rendered.
