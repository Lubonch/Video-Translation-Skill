# Demo workspace

A text-only example workspace. It contains no video and no copyrighted media, just enough
state to validate and inspect.

```bash
vts validate examples/demo-workspace
vts qa --series demo examples/demo-workspace
vts translate brief --series demo --key 01 examples/demo-workspace
```

What you should see:

- `validate` exits 0.
- `qa` exits 0 with a pending `render` item: the target subtitle exists, but no delivery is
  registered and no media is shipped.
- `translate brief` prints the confirmed glossary, the cast, and both cues.

To try rendering, put your own `01.mkv` in `series/demo/Original/` and run:

```bash
vts render --series demo --key 01 examples/demo-workspace
```

The example deliberately omits `series/demo/temp/` and the runtime skill mirror; both are
created on demand.
