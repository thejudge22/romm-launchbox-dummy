# AGENTS.md — romm-launchbox-dummy

Guidance for AI coding agents working in this repository.

## Purpose & Scope

`romm-launchbox-dummy` is a zero-dependency Python 3 CLI that streams LaunchBox's `Metadata.zip` (`Platforms.xml` + `Metadata.xml`) and generates RomM-compatible 0-byte placeholder files (`<out>/<platform_slug>/<Sanitized Title> (launchbox-<DatabaseID>).dummy`).

- **Read-only toward RomM:** Never write directly into a RomM library, call RomM's API, or modify RomM config. The user copies generated platform folders into RomM manually.
- **All games by default:** Every `<Game>` entry for requested platforms is emitted regardless of `<ReleaseType>` (including `Unreleased`, `Homebrew`, `Unlicensed`, `ROM Hack`, and untagged). Filtering is opt-in via `--release-types`.
- **Stdlib only:** Keep Python 3.10+ standard library only (`argparse`, `json`, `os`, `pathlib`, `re`, `sys`, `unittest`, `urllib.request`, `xml.etree.ElementTree`, `zipfile`). Do not add third-party dependencies.

## Key Files

| File | Responsibility |
| --- | --- |
| `romm_launchbox_dummy.py` | Complete CLI & module: cache download, slug/extension validation, title sanitization, platform resolution, streaming XML parser, file emitter. |
| `platform_map.json` | Authoritative mapping (`by_launchbox_name` and `by_slug`) extracted from upstream RomM (`backend/handler/metadata/launchbox_handler/platforms.py` + `backend/utils/platform_slugs.py`). |
| `test_romm_launchbox_dummy.py` | `unittest` suite covering all modules and edge cases using synthetic in-memory/temp `Metadata.zip` fixtures. |
| `docs/superpowers/specs/` | Approved design doc. |
| `docs/superpowers/plans/` | Implementation plan and Review Focus checklist. |

## Verification

Run the full unit test suite after any edit:

```bash
python3 -m unittest discover -s . -v
```

Optional live smoke test (uses cached `Metadata.zip` without writing files):

```bash
./romm_launchbox_dummy.py --dry-run dc
```

## Critical Invariants & Pitfalls

- **Always stream `Metadata.xml` with `ET.iterparse(..., events=("end",))` + `elem.clear()`.** `Metadata.xml` is >500 MB uncompressed; never load it with `ET.parse()`.
- **Keep placeholder files 0 bytes and non-archive extensions.** RomM intentionally leaves stored hashes blank for 0-byte files so empty digests never pollute hash-based matching. Archive extensions (`.zip`, `.7z`, etc.) trigger RomM's archive inspector and cause scan errors on empty files.
- **Strip both leading and trailing dots/spaces in `_sanitize_title`.** Real LaunchBox titles like `.hack//Infection` otherwise become Linux/Docker hidden dotfiles that RomM skips during scans.
- **Enforce UTF-8 255-byte filename cap.** Truncate the sanitized title byte-safely before appending ` (launchbox-<id>)<ext>` so multibyte titles never fail with `ENAMETOOLONG`.
- **Require numeric `<DatabaseID>` (`db_id.isdigit()`).** RomM's filename tag regex is `\(launchbox-(\d+)\)` and unvalidated IDs containing `/` would break path joins.
- **Validate `--slug` strictly (`validate_slug`).** Never allow path separators, `.`/`..`, or absolute paths to escape `--out`.
- **Validate downloaded zips before `os.replace`.** Download to a `.part` file, confirm `Platforms.xml` and `Metadata.xml` exist inside the zip, and clean up `.part` on any failure so truncated/HTML responses never poison the cache.
- **Never overwrite existing non-zero files.** The emitter skips touching paths where an existing file has `st_size > 0`.

## Refreshing `platform_map.json`

When upstream RomM adds or renames LaunchBox platform mappings, regenerate `platform_map.json` from:
- `https://raw.githubusercontent.com/rommapp/romm/master/backend/utils/platform_slugs.py` (`UniversalPlatformSlug`)
- `https://raw.githubusercontent.com/rommapp/romm/master/backend/handler/metadata/launchbox_handler/platforms.py` (`LAUNCHBOX_PLATFORM_LIST`)

When multiple RomM slugs share a LaunchBox platform (e.g. `nes`/`famicom`, `snes`/`sfam`), keep all slugs in `by_slug` and choose the canonical folder slug in `by_launchbox_name`.
