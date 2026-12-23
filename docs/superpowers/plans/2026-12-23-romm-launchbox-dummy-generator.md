# RomM LaunchBox Dummy ROM Generator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a zero-dependency Python CLI tool that streams LaunchBox's `Metadata.zip` and generates RomM-ready `<platform_slug>/<Sanitized Title> (launchbox-<DatabaseID>).dummy` 0-byte placeholder folders for any requested platform(s).

**Architecture:** Three focused units at the repository root: a static `platform_map.json` generated from RomM's official LaunchBox platform mapping, a core Python module/CLI `romm_launchbox_dummy.py` (cache/download, platform resolution, filename sanitization, streaming XML parser, file emitter, CLI), and a `unittest` suite `test_romm_launchbox_dummy.py` covering every unit and edge case.

**Tech Stack:** Python 3 (stdlib only: `argparse`, `json`, `pathlib`, `re`, `unittest`, `urllib.request`, `xml.etree.ElementTree`, `zipfile`).

**Spec:** `docs/superpowers/specs/2026-12-23-romm-launchbox-dummy-generator-design.md`

## Global Constraints

- Python 3.10+ standard library only — zero third-party packages.
- All files live at the repository root (`romm_launchbox_dummy.py`, `platform_map.json`, `test_romm_launchbox_dummy.py`).
- Default behavior emits **all games** (every `<ReleaseType>`, including unreleased, homebrew, unlicensed, ROM hacks, and untagged).
- Default output root is the current working directory (`.`), creating `<out>/<platform_slug>/<Sanitized Title> (launchbox-<DatabaseID>)<ext>` as 0-byte files.
- Never touch or write directly to a RomM library.
- Stream `Metadata.xml` with `ET.iterparse(..., events=("end",))` and `elem.clear()` — never `ET.parse()` the full file.
- Default extension is `.dummy`; archive extensions (`.zip`, `.7z`, `.rar`, `.tar`, `.gz`) are rejected unless explicitly overridden.

## Review Focus

- **Illegal filename characters in LaunchBox titles** (`:`, `/`, `\`, `?`, `*`, `"`, `<`, `>`, `|`, control chars, trailing dots/spaces) must be cleanly sanitized without losing readability (`:` → ` - `) or creating nested directories — pinned in Task 2.
- **Overlong UTF-8 titles exceeding 255 bytes** must be truncated byte-safely before appending ` (launchbox-<id>)<ext>` so file creation never fails with `ENAMETOOLONG` — pinned in Task 2.
- **Malformed XML entries** (missing `<Name>`, missing `<DatabaseID>`, or duplicate `<DatabaseID>` on the same platform) must be skipped cleanly and counted rather than crashing or creating broken filenames — pinned in Task 3.
- **Unmapped LaunchBox platforms** (present in `Platforms.xml` but absent from RomM's LaunchBox mapping) must support `--slug` override or emit a clear warning with a slugified fallback rather than silently writing an unrecognized folder name — pinned in Task 2 & Task 4.
- **Interrupted `Metadata.zip` downloads** must write to a `.part` file and atomically rename on success so a partial download never poisons the cache — pinned in Task 4.

---

### Task 1: Generate Authoritative RomM ↔ LaunchBox Platform Map

**Files:**
- Create: `platform_map.json`
- Test: `test_romm_launchbox_dummy.py`

**Interfaces:**
- Produces: `platform_map.json` with structure `{"by_launchbox_name": {"Sega Dreamcast": "dc", ...}, "by_slug": {"dc": "Sega Dreamcast", ...}}` (all RomM-supported LaunchBox platforms extracted from RomM's `platforms.py` + `platform_slugs.py`).

- [ ] **Step 1: Write the failing test**

Add `TestPlatformMap` in `test_romm_launchbox_dummy.py`:

```python
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).parent


class TestPlatformMap(unittest.TestCase):
    def test_platform_map_contains_known_platforms(self):
        data = json.loads((ROOT / "platform_map.json").read_text(encoding="utf-8"))
        by_name = data["by_launchbox_name"]
        by_slug = data["by_slug"]
        self.assertGreaterEqual(len(by_name), 150)
        self.assertEqual(by_name["Sega Dreamcast"], "dc")
        self.assertEqual(by_name["Super Nintendo Entertainment System"], "snes")
        self.assertEqual(by_name["Sony Playstation"], "psx")
        self.assertEqual(by_slug["dc"], "Sega Dreamcast")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest test_romm_launchbox_dummy.py -v`
Expected: FAIL (`FileNotFoundError` for `platform_map.json`).

- [ ] **Step 3: Generate `platform_map.json` from the fetched RomM source files**

Parse `$TMPDIR/romm_platform_slugs.py` and `$TMPDIR/romm_lb_platforms.py` (using `ast`) to extract every `UPS.<MEMBER> -> slug` and `UPS.<MEMBER> -> LaunchBox name`, resolving duplicate LaunchBox names deterministically (preferring primary slug when multiple RomM slugs share a LaunchBox platform, e.g. `nes` over `famicom`, `snes` over `sfam`, `genesis` over `sms`/`megadrive`). Write sorted JSON to `platform_map.json`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest test_romm_launchbox_dummy.py -v`
Expected: PASS.

---

### Task 2: Filename Sanitization, Extension Validation, and Platform Resolution

**Files:**
- Create: `romm_launchbox_dummy.py`
- Modify: `test_romm_launchbox_dummy.py`

**Interfaces:**
- Consumes: `platform_map.json` from Task 1.
- Produces:
  - `validate_extension(ext: str, allow_archive: bool = False) -> str`
  - `build_dummy_filename(title: str, database_id: str, ext: str = ".dummy") -> str`
  - `load_platform_map(map_path: Path | None = None) -> dict[str, dict[str, str]]`
  - `resolve_platform(query: str, available_lb_platforms: set[str], platform_map: dict[str, dict[str, str]], slug_override: str | None = None) -> tuple[str, str, bool]` (returns `(launchbox_name, romm_slug, is_mapped)`).

- [ ] **Step 1: Write failing tests for sanitization, extension validation, and platform resolution**

Add `TestFilenameAndPlatformResolution` to `test_romm_launchbox_dummy.py`:
- `test_sanitize_illegal_chars`: `build_dummy_filename('18 Wheeler: American / Pro? "Trucker"*', "10587")` → `'18 Wheeler - American Pro Trucker (launchbox-10587).dummy'` (no `/`, `\`, `:`, `?`, `*`, `"`, `<`, `>`, `|`, control chars, or trailing dots).
- `test_truncate_overlong_utf8_title`: 300-char multibyte title (`"あ" * 120`) produces a filename whose UTF-8 encoded length is `<= 255` bytes and ends with `" (launchbox-999).dummy"`.
- `test_reject_archive_extensions`: `validate_extension(".zip")` and `validate_extension("7z")` raise `ValueError`; `validate_extension("dummy")` returns `".dummy"`; `validate_extension(".zip", allow_archive=True)` returns `".zip"`.
- `test_resolve_by_slug_and_name_case_insensitive`: `"dc"` and `"sega dreamcast"` both resolve to `("Sega Dreamcast", "dc", True)`.
- `test_resolve_unmapped_platform_fallback_and_override`: an unmapped LaunchBox platform `"Custom Console 2000"` resolves to `("Custom Console 2000", "custom-console-2000", False)` without override, and `("Custom Console 2000", "my-slug", True)` with `slug_override="my-slug"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m unittest test_romm_launchbox_dummy.py -v`
Expected: FAIL (`ModuleNotFoundError` for `romm_launchbox_dummy`).

- [ ] **Step 3: Implement the four functions in `romm_launchbox_dummy.py`**

Implement `validate_extension`, `build_dummy_filename`, `load_platform_map`, and `resolve_platform` in `romm_launchbox_dummy.py`. Ensure UTF-8 byte-safe truncation pops whole characters until `len(encoded) <= 255`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m unittest test_romm_launchbox_dummy.py -v`
Expected: PASS.

---

### Task 3: Streaming `Metadata.zip` Parser & Dummy File Emitter

**Files:**
- Modify: `romm_launchbox_dummy.py`
- Modify: `test_romm_launchbox_dummy.py`

**Interfaces:**
- Consumes: `build_dummy_filename` from Task 2.
- Produces:
  - `read_available_platforms(zip_path: Path) -> list[str]`
  - `generate_dummy_files(zip_path: Path, target_platforms: dict[str, str], out_dir: Path, ext: str = ".dummy", release_types: set[str] | None = None, dry_run: bool = False) -> dict[str, dict[str, int]]`
    where `target_platforms` maps `{launchbox_name: romm_slug}` and the return value maps `{launchbox_name: {"created": int, "skipped_malformed": int, "skipped_duplicate": int, "filtered_out": int}}`.

- [ ] **Step 1: Write failing tests with an in-memory/temp synthetic `Metadata.zip`**

Add `TestStreamingAndEmit` to `test_romm_launchbox_dummy.py` using a temp `Metadata.zip` containing `Platforms.xml` and `Metadata.xml` with:
- Released, Homebrew, Unreleased, ROM Hack, and untagged `<Game>` entries for `Sega Dreamcast`, plus one game for `Nintendo 64`.
- One malformed `<Game>` missing `<DatabaseID>` and one missing `<Name>`.
- One duplicate `<DatabaseID>` entry.
Assert:
- `test_default_emits_all_release_types`: with `release_types=None`, all 5 valid Dreamcast games (including Unreleased, Homebrew, ROM Hack, untagged) are created as 0-byte files under `<out>/dc/`, malformed entries are counted in `skipped_malformed == 2`, duplicate ID in `skipped_duplicate == 1`, and N64 is untouched.
- `test_release_types_filter`: with `release_types={"released"}` (case-insensitive), only the `Released` game is emitted and the rest are counted in `filtered_out`.
- `test_dry_run_creates_no_files`: with `dry_run=True`, counts match but `<out>/dc` is not created.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m unittest test_romm_launchbox_dummy.py -v`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implement `read_available_platforms` and `generate_dummy_files`**

Stream `Metadata.xml` with `ET.iterparse(f, events=("end",))`, calling `elem.clear()` after `<Game>`, `<GameImage>`, and `<GameAlternateName>`. Track `seen_ids` per platform. Create 0-byte files with `path.touch(exist_ok=True)` (never overwriting non-zero existing files — if a non-zero file exists at the exact path, skip it rather than truncating).

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m unittest test_romm_launchbox_dummy.py -v`
Expected: PASS.

---

### Task 4: Atomic Cache Download, CLI Entrypoint, and Real End-to-End Verification

**Files:**
- Modify: `romm_launchbox_dummy.py`
- Modify: `test_romm_launchbox_dummy.py`

**Interfaces:**
- Consumes: all functions from Tasks 1–3.
- Produces:
  - `ensure_metadata_zip(cache_path: Path, refresh: bool = False, url: str = METADATA_ZIP_URL) -> Path`
  - `main(argv: list[str] | None = None) -> int` (executable CLI with `#!/usr/bin/env python3`).

- [ ] **Step 1: Write failing tests for atomic download and CLI**

Add `TestCacheAndCLI` to `test_romm_launchbox_dummy.py`:
- `test_atomic_download_leaves_no_corrupt_cache_on_error`: mock `urllib.request.urlopen` to fail mid-stream; assert `cache_path` does not exist and no `.part` file remains.
- `test_cli_list_platforms`: run `main(["--metadata-zip", str(tmp_zip), "--list-platforms", "dreamcast"])`, assert exit code 0 and `"Sega Dreamcast"` + `"dc"` in stdout.
- `test_cli_generate_and_unmapped_warning`: run `main(["--metadata-zip", str(tmp_zip), "--out", str(tmp_out), "dc"])`, assert exit code 0 and 0-byte files exist under `<tmp_out>/dc/`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m unittest test_romm_launchbox_dummy.py -v`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implement `ensure_metadata_zip` and `main` in `romm_launchbox_dummy.py`**

Implement atomic `.part` download with cleanup on exception, and `argparse` CLI supporting:
- Positional `platforms` (1+ platform names/slugs, or `all`)
- `--list-platforms [QUERY]`
- `--out PATH` (default `.`)
- `--ext EXT` (default `.dummy`)
- `--allow-archive-ext`
- `--slug SLUG` (for a single unmapped platform)
- `--release-types TYPE [TYPE ...]` (default: all)
- `--metadata-zip PATH` (default `~/.cache/romm-launchbox-dummy/Metadata.zip`)
- `--refresh`
- `--dry-run`

Make `romm_launchbox_dummy.py` executable (`chmod +x`).

- [ ] **Step 4: Run full unit test suite + real live dry-run against cached `Metadata.zip`**

Run:
1. `python3 -m unittest test_romm_launchbox_dummy.py -v`
2. `python3 romm_launchbox_dummy.py --dry-run dc`

Expected: All tests PASS; real dry-run reports 923 Dreamcast games under `dc/` in ~5 seconds with 0 errors.
