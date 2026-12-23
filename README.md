# romm-launchbox-dummy

Generate 0-byte, LaunchBox-tagged placeholder ROM folders for [RomM](https://romm.app/) so you can browse complete platform catalogs (descriptions, cover art, screenshots) without owning the actual ROM/ISO files.

## How It Works

1. Downloads and caches LaunchBox's public [`Metadata.zip`](https://gamesdb.launchbox-app.com/Metadata.zip) (~107 MB) to `~/.cache/romm-launchbox-dummy/Metadata.zip` (atomic download with zip validation).
2. Streams `Metadata.xml` (~530 MB) directly out of the zip using Python's standard library (`zipfile` + `xml.etree.ElementTree.iterparse`).
3. Maps each LaunchBox platform name to its RomM platform folder slug via `platform_map.json` (178 platforms / 181 RomM slugs derived from RomM's own `platforms.py` and `platform_slugs.py`).
4. Creates `<out>/<platform_slug>/<Sanitized Title> (launchbox-<DatabaseID>).dummy` as 0-byte files.

RomM explicitly handles 0-byte files cleanly (leaving stored hashes blank so they never pollute hash lookups) and matches `(launchbox-<id>)` filename tags directly against its local LaunchBox database with zero external rate limits.

## Requirements

- Python 3.10+ (standard library only — no `pip install` or virtualenv required).
- In RomM, enable the LaunchBox metadata provider:
  - `LAUNCHBOX_API_ENABLED=true`
  - `ENABLE_SCHEDULED_UPDATE_LAUNCHBOX_METADATA=true`

## Browser GUI

A lightweight local web UI is included so you don't have to remember CLI flags (a minimal stdlib `http.server` is used because browsers cannot stream a 530 MB local zip or write platform folders to disk directly):

```bash
./web_ui.py
# or
./romm_launchbox_dummy.py --web
```

This starts a local server on `http://127.0.0.1:8765` and opens your browser automatically. Use `--port PORT` to change the port or `--no-browser` to skip auto-opening.

## CLI Usage

Run the script from whatever directory you want the `<platform_slug>/` folders created in (or pass `--out PATH`):

```bash
# List available LaunchBox platforms and their RomM folder slugs (optional search filter)
./romm_launchbox_dummy.py --list-platforms
./romm_launchbox_dummy.py --list-platforms dreamcast

# Generate all Sega Dreamcast games into ./dc/
# Includes all ReleaseTypes by default (Released, Homebrew, Unlicensed, Unreleased, ROM Hack, untagged)
./romm_launchbox_dummy.py dc

# Generate multiple platforms at once (accepts RomM slugs or LaunchBox names, case-insensitive)
./romm_launchbox_dummy.py dc snes psx "Sega Saturn"

# Generate all RomM-mapped LaunchBox platforms
./romm_launchbox_dummy.py all

# Preview counts without writing files
./romm_launchbox_dummy.py --dry-run dc snes

# Filter to specific ReleaseTypes (optional)
./romm_launchbox_dummy.py --release-types Released dc

# Force a fresh download of Metadata.zip
./romm_launchbox_dummy.py --refresh dc
```

Copy the generated `<platform_slug>/` folder(s) into your RomM `roms/` directory when ready, then trigger a scan in RomM.

## CLI Options

| Flag | Default | Description |
| --- | --- | --- |
| `platforms` | — | One or more LaunchBox platform names, RomM slugs, or `all`. |
| `--list-platforms [QUERY]` | — | List LaunchBox platforms and RomM slugs, optionally filtered by substring. |
| `--out PATH` | `.` | Output root directory (`<out>/<platform_slug>/...`). |
| `--ext EXT` | `.dummy` | File extension for 0-byte placeholders. Archive extensions (`.zip`, `.7z`, `.rar`, `.tar`, `.gz`, `.bz2`, `.xz`) are rejected unless `--allow-archive-ext` is passed. |
| `--allow-archive-ext` | off | Override the archive-extension safety check (not recommended for RomM). |
| `--slug SLUG` | — | Custom folder slug when requesting a single platform (validated to prevent path traversal). |
| `--release-types TYPE ...` | all games | Optional case-insensitive `ReleaseType` filter (e.g. `Released`, `Homebrew`). |
| `--metadata-zip PATH` | `~/.cache/romm-launchbox-dummy/Metadata.zip` | Local cache path for `Metadata.zip`. |
| `--refresh` | off | Re-download `Metadata.zip` even if cached. |
| `--dry-run` | off | Parse and report counts without creating folders or files. |

## Running Tests

```bash
python3 -m unittest discover -s . -v
```

## Project Layout

- `romm_launchbox_dummy.py` — main CLI and library module (`--web` launches the GUI).
- `web_ui.py` — stdlib `ThreadingHTTPServer` backend for the browser GUI (`127.0.0.1` only).
- `web/index.html` — self-contained HTML/CSS/JS frontend (light/dark mode, zero frameworks).
- `platform_map.json` — LaunchBox platform name ↔ RomM slug lookup table.
- `test_romm_launchbox_dummy.py` & `test_web_ui.py` — `unittest` suites.
- `docs/superpowers/specs/` — design specs.
- `docs/superpowers/plans/` — implementation plans.
