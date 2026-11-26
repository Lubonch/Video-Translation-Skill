# Installation

Two supported modes: the `vts` CLI, or a manual copy of skills and language packs with no
Python package. Both expose the same procedures and data.

## Requirements

| Item | Required for | Notes |
|---|---|---|
| Python 3.10+ | CLI, validation, QA, render orchestration | The skills alone work without it |
| PyYAML 6+ | CLI | Installed as a package dependency |
| ffmpeg | Embedded track extraction, render, burned-in removal | Resolved by config, `PATH`, or portable folder |
| ffprobe | Verification and probing | Ships with ffmpeg |
| hunspell or aspell | Deterministic spelling candidates | Optional; packs declare `spelling: none` to skip |

`vts doctor` reports what it finds and the origin of each tool.

## CLI install

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -e .
vts --version
```

Without an editable install, run from the repository:

```bash
# Linux/macOS
PYTHONPATH=engine python -m vts --version

# Windows PowerShell
$env:PYTHONPATH="engine"; python -m vts --version
```

## Manual install (no Python package)

1. Copy `skills/` into your runtime skills directory, for example `.opencode/skills/`.
   Each skill is a directory with a `SKILL.md`.
2. Copy `languages/*.yaml` somewhere readable. Point `VTS_LANGUAGES` at that directory, or
   keep them in the workspace at `.vts/languages/`.
3. Optionally use `vts link-skills` when the CLI is available:

   ```bash
   vts link-skills --mode copy --force my-workspace
   ```

   `--mode link` creates a directory symlink (or junction on Windows) when permitted.

Reading, translating, and reviewing work without the CLI; validation, manifests, retiming,
rendering, QA evidence, and the registry need it.

## ffmpeg resolution order

1. Explicit path in `.vts/config.yaml`:

   ```yaml
   tools:
     ffmpeg: C:/tools/ffmpeg/bin/ffmpeg.exe
     ffprobe: C:/tools/ffmpeg/bin/ffprobe.exe
   ```

2. `PATH`.
3. Portable distribution inside the workspace: `ffmpeg-*/bin/ffmpeg` or
   `ffmpeg-*/bin/ffmpeg.exe`.

A broken explicit path is an error. A missing tool is a warning until a command needs it.

## Platform matrix

| Task | Windows | Linux |
|---|---|---|
| `vts init`, `validate`, `doctor` | Yes | Yes |
| `series add`, `context *`, `skill render` | Yes | Yes |
| `source` (local) | Yes | Yes |
| `source` (embedded) | Requires ffmpeg/ffprobe | Requires ffmpeg/ffprobe |
| `retime`, `translate check` | Yes | Yes |
| `render` softsub/hardsub | Requires ffmpeg/ffprobe | Requires ffmpeg/ffprobe |
| `qa` gate and evidence | Yes | Yes |
| `burned *` | Requires ffmpeg/ffprobe | Requires ffmpeg/ffprobe |
| Directory link mode | Symlink or `mklink /J` | Symlink |

Notes:

- Paths are handled with `pathlib`; UTF-8 is used for every file read and write.
- ASS paths with `[`, `]`, or `'` are copied to `temp/` with a clean name before the `ass=`
  filter.
- ffmpeg executable names are resolved with the platform suffix automatically.

## First run

```bash
vts init my-workspace --name "My Workspace" --target es
vts doctor my-workspace
vts series add demo --name "Demo Series" --target es --source en my-workspace
vts validate my-workspace
```

If `doctor` reports no ffmpeg, validation and context work still proceed; rendering and
embedded sourcing will ask for it later.

## Upgrading

```bash
pip install -e . --upgrade
vts validate my-workspace
```

Schema changes and migrations are documented in [versioning.md](versioning.md).
