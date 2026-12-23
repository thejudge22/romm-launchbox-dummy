# Local Web GUI — Design

**Date:** 2026-12-23
**Status:** Approved

## Intent & Why

Provide a zero-dependency local browser UI for `romm-launchbox-dummy` so users can search/pick platforms, adjust options, preview/generate dummy ROM folders, and refresh `Metadata.zip` without memorizing CLI flags.

## Architecture

- `web_ui.py`: Python stdlib `ThreadingHTTPServer` bound strictly to `127.0.0.1` (default port `8765`, auto-opens browser unless `--no-browser`), serving `web/index.html` and three JSON endpoints:
  - `GET /api/platforms` — cache status (`cache_exists`, `cache_mtime`, `cache_size_mb`), `default_out`, and platform list (`name`, `slug`, `mapped`). Returns immediately when `Metadata.zip` is not yet cached so the UI never blocks on first load.
  - `POST /api/refresh` — downloads/refreshes `Metadata.zip` atomically and returns the updated `/api/platforms` payload.
  - `POST /api/generate` — validates inputs, resolves platforms via `romm_launchbox_dummy`, runs `generate_dummy_files`, and returns per-platform counts and warnings.
- `web/index.html`: Self-contained HTML/CSS/vanilla JS single page with `prefers-color-scheme` light/dark support, searchable multi-select platform list, ReleaseType filter (all games by default), Dry Run toggle, live equivalent CLI command with Copy button, and results panel.
- CLI integration: `./romm_launchbox_dummy.py --web [--port 8765] [--no-browser]` launches the same server.

## Constraints

- Python 3.10+ stdlib only; zero frontend frameworks, CDNs, or build steps.
- Binds `127.0.0.1` only.
- Same defaults as CLI: all games included by default, output directory defaults to current working directory, `.dummy` extension.
