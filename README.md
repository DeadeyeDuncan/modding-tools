# modding-tools

Command-line tools for running a **manual** (mod-manager-free) game-mod setup on Windows: stage, vet, deploy, verify and remove mods through small Python CLIs that check their own work, instead of hand-rolled `7z x`, `robocopy` and `Plugins.txt` edits.

![Platform: Windows](https://img.shields.io/badge/platform-Windows-blue) ![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-blue)

## Features

- **Staged install pipeline**: full-extract to a timestamped staging dir, verified file count/size against the archive listing.
- **Pre-deploy vets**: FOMOD option tree + picks, DLL checks (x64, declared SKSE runtime, Address Library), plugin masters and ESL flag.
- **Conflict sweep**: lists files that overlap with Data and names the mod that currently owns each one.
- **Safe deploy and remove**: refuses while the game is running; removals quarantine files, never delete them.
- **Validated ledger**: `ledger.py` is the only writer of the install ledger and manifests, with backups and atomic writes.
- **Plugins.txt manager**: BOM/CRLF-safe enable/disable/snapshot/diff; the DynDOLOD block stays last.
- **LOD regen guards**: `lodregen pre/post` brackets a manual PGPatcher → TexGen → DynDOLOD run without driving the GUIs.
- **Session snapshots**: `snapshot take/diff` catches drift in plugins, SKSE DLLs, watched INI/ENB keys and Steam auto-update.
- **Read-only forensics**: BSA index, plugin masters/MODL dump and NIF texture-reference audit for missing-mesh/texture bugs.
- **No dependencies**: Python standard library only; machine paths live in `modkit.json`, not in code.

**Game support:** Skyrim Special Edition (full), Cyberpunk 2077 (thin preset, no plugin system), Kenshi (`intake` / `stage` / `status` only).

## Quick start

**Requirements:** Windows, Python 3.8+ (`py` launcher), [7-Zip](https://www.7-zip.org/). `BSArch64.exe` only for `forensics/bsa_index.py`.

1. Get the code:
   ```powershell
   git clone https://github.com/DeadeyeDuncan/modding-tools.git
   cd modding-tools
   ```
2. Edit `modkit.json`: set `sevenzip`, `staging_root`, and each game's `data_dir`, `plugins_txt`, `process_names`, `backups_dir`.
3. Check for unfinished installs:
   ```powershell
   py -3 modkit.py status --game skyrim
   ```
4. Install a mod, step by step:
   ```powershell
   py -3 modkit.py stage "C:\dl\SomeMod-12345-1-0.7z" --game skyrim
   py -3 modkit.py dllvet --game skyrim
   py -3 modkit.py esp --game skyrim
   py -3 modkit.py conflicts --game skyrim
   py -3 modkit.py deploy --game skyrim --anchor "SkyUI_SE.esp"
   py -3 modkit.py verify --game skyrim
   ```

## Usage

Run `py -3 modkit.py <command> --game <game>`. The full pipeline is:

```
intake -> stage -> fomod (if present) -> dllvet -> esp -> conflicts -> deploy -> verify
```

Steps without `--staging` use the latest staging dir.

| Command | What it does |
|---|---|
| `intake` / `stage` | Scan downloads (wrong-game and already-installed checks) / full-extract and verify |
| `fomod`, `dllvet`, `esp` | Vet the staged payload |
| `conflicts` | File-overlap sweep against Data + manifests |
| `deploy` / `remove` | robocopy into Data + enable + ledger add / quarantine + disable + ledger remove |
| `verify` / `status` | Post-deploy diff / list incomplete installs |
| `plugins` | `list`, `enable`, `disable`, `snapshot`, `diff` on `Plugins.txt` |
| `lodregen`, `snapshot`, `openitems` | LOD-regen guards, session snapshots, open-items tracker |

| Exit code | Meaning |
|---|---|
| `0` | Clean |
| `1` | Error or verify findings |
| `2` | Warned, drift, or refused pending vets (usually overridable with `--force`) |

**Config lookup order:** `--config <path>`, then the `MODKIT_CONFIG` env var, then `modkit.json` next to the code.

See the [reference](docs/reference.md) for every flag, the config schema, `ledger.py`, `forensics/`, the safety model and the repo layout.

<details>
<summary><b>Testing</b></summary>

Tests use `pytest` against synthetic fixtures under `tmp_path`, so no test touches real game directories. Tests that need 7-Zip are skipped when it isn't installed.

```powershell
py -3 -m pytest        # from the repo root
```

There are 320 test functions across 23 test files.

</details>

<details>
<summary><b>Design docs</b></summary>

- `docs/2026-07-11-BUILD-ORDER.md`: the five builds and their order.
- `docs/2026-07-11-modkit-design.md`: modkit design spec.
- `docs/runbooks/lod-regen-runbook.md`: LOD regen ritual and failure playbook.
- `docs/skills/mod-bug-triage-SKILL.md` and `adoption/`: Claude Code skill, memory-pin copies and the advisory `modkit-guard.py` hook.

</details>

## Status

Built in July 2026 as five sequenced builds (see `docs/2026-07-11-BUILD-ORDER.md`): the modkit core, a mod-bug-triage skill, `lodregen`, `snapshot`/`openitems`, and the forensics kit.

- No release tags or package version; the git history is the record.
- The Kenshi preset is staging-only for now.
- The forensics kit ships three of the eight originally planned tools.
