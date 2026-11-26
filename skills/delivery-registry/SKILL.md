---
name: delivery-registry
description: Use when answering what was generated, what is pending, or whether a delivery is still current. Maintains generated.md as the only generation truth, with subtitle fingerprints and a derived root aggregate.
---

# Delivery Registry

## Overview

`generated.md` is the only answer to "what was generated". It is written only from verified
outputs, carries a fingerprint of the subtitle used, and is never inferred from the presence
of files in `Generados/`.

## When to Use

- The user asks if an episode is done.
- A subtitle was corrected and the delivery may be stale.
- A batch needs its root aggregate rebuilt.

## Entry Format

```text
- <filename> <!-- sub=<sha256(subtitle)[:8] -->
```

An entry without `sub=` is a historical entry: reported as `missing_fingerprint`, completed on
the next re-render. It never blocks on its own.

Typed sections change the inventory:

- `Diferidos`: episodes intentionally not processed, with reason.
- `Duplicados`: derived key mapped to a base key, identity verified by size and hash.
- `No entregable`: material that cannot be delivered, with reason.

## Process

1. Register through the renderer, not by hand:

   ```bash
   vts render --series <code> --key <key> <workspace>
   ```

2. Rebuild the root aggregate after series registries change:

   ```bash
   vts registry aggregate <workspace>
   ```

   The root `generated.md` is derived exactly from the series registries; the entry count
   must equal their sum.

3. Inspect:

   ```bash
   vts registry show --series <code>
   vts registry show
   ```

4. When a subtitle is corrected, re-render. The fingerprint stops matching and QA marks the
   delivery `regenerate` until it is replaced.

5. A duplicate is valid only while the declared files match in size and hash. When they stop
   matching, QA emits a blocking defect and the derived key returns to pending.

## Rules

- Write an entry only after verifying the file and its tracks.
- Never register a nonexistent filename and never duplicate an entry.
- Never use the output folder as evidence of progress.
- The root aggregate is derived. Do not add entries that contradict a series registry.
- A deferred, duplicate, or non-deliverable decision needs a reason; it is data, not prose.
- Do not delete history silently: supersede an entry by re-rendering, and keep exclusion
  decisions in their typed sections.

## Common Mistakes

| Mistake | Correct behavior |
|---|---|
| Listing `Generados/` to report progress | Read `generated.md` |
| Appending a second line for a re-render | Replace the entry; fingerprints identify the subtitle |
| Registering before ffprobe verification | Verify first, then register |
| Editing the root aggregate by hand | Run `vts registry aggregate` |
| Declaring duplicates without verifying size and hash | Verify, or let QA report the mismatch |
