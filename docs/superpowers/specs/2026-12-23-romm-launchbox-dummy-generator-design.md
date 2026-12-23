# RomM LaunchBox Dummy ROM Generator — Design

**Date:** 2026-12-23
**Status:** Approved

## Intent & Why

Generate 0-byte placeholder files tagged with LaunchBox database IDs (`<Title> (launchbox-<DatabaseID>).dummy`) for any platform in LaunchBox's `Metadata.zip`, organized into RomM platform-slug folders under the current working directory. Mark can then copy those folders into his RomM library to browse complete platform catalogs (descriptions, box art, screenshots) and decide which games are worth buying and playing, without needing real ROMs or noisy random-byte files.

## Goals

- Support any platform in LaunchBox's `Metadata.zip` (not limited to Dreamcast), selectable by LaunchBox name, RomM slug, or `all`.
- Include **all games by default** (released, unreleased, homebrew, unlicensed, ROM hacks, and untagged), with an optional `--release-types` filter.
- Create `<output_dir>/<romm_slug>/<Sanitized Title> (launchbox-<DatabaseID>).dummy` (defaulting `<output_dir>` to the current working directory `.`). Never touch or write directly to a RomM library.
- Stream `Metadata.xml` (~530 MB) with `xml.etree.ElementTree.iterparse` + `elem.clear()` using Python 3 stdlib only (no third-party packages).
- Cache `Metadata.zip` locally with atomic downloads and a `--refresh` flag.

## Non-Goals & Anti-Goals

- Do not copy files into RomM, call RomM's API, or modify any RomM config.
- Do not write random bytes into placeholder files (0-byte files are intentional for RomM).
- Do not allow archive extensions (`.zip`, `.7z`, `.rar`, `.tar`, `.gz`) by default, as they trigger RomM's archive inspector on empty files.

## Constraints

- Python 3.10+ standard library only (runs on macOS/Linux without a venv).
- Lives at the repository root (`romm_launchbox_dummy.py`, `platform_map.json`, `test_romm_launchbox_dummy.py`).
- Authoritative LaunchBox-name ↔ RomM-slug mapping derived from RomM's `backend/handler/metadata/launchbox_handler/platforms.py` and `backend/utils/platform_slugs.py`.

## Approaches Considered

1. **LaunchBox `Metadata.zip` → 0-byte `(launchbox-<id>).dummy` files (Selected):** Single public zip download, zero API keys, zero rate limits, covers ~190 platforms, and RomM matches locally against its own copy of `Metadata.zip`.
2. **IGDB API → `(igdb-<id>).dummy` files:** Richer ratings/descriptions, but requires Twitch/IGDB OAuth credentials and paginated API calls per platform.
3. **Redump/No-Intro DAT + Retool → Hasheous → `(igdb-<id>).dummy`:** Best for strict 1G1R physical releases, but requires obtaining per-platform DATs and querying Hasheous per hash.

## Decisions Made

- **All games by default** (Mark's requirement): emit every `<Game>` entry for requested platforms regardless of `<ReleaseType>`, with optional `--release-types` filtering.
- **Output layout** (Mark's requirement): create `./<platform_slug>/...` under where the script runs (overridable via `--out`).
- **Extension** (proposed & accepted): `.dummy` by default (overridable via `--ext`).
- **Cache path** (builder's call): `~/.cache/romm-launchbox-dummy/Metadata.zip` (overridable via `--metadata-zip`, refreshed with `--refresh`).
