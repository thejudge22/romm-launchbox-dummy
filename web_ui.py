#!/usr/bin/env python3
"""Minimal local web GUI server for romm-launchbox-dummy (Python stdlib only)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import threading
import webbrowser
import xml.etree.ElementTree as ET
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from romm_launchbox_dummy import (
    DEFAULT_CACHE_PATH,
    ensure_metadata_zip,
    generate_dummy_files,
    load_platform_map,
    read_available_platforms,
    resolve_platform,
    validate_extension,
)

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX_HTML_PATH = WEB_DIR / "index.html"
MAX_BODY_BYTES = 1024 * 1024  # 1 MB


def _build_platforms_payload(cache_path: Path, default_out: Path) -> dict[str, Any]:
    if not cache_path.exists():
        return {
            "ok": True,
            "cache_exists": False,
            "cache_path": str(cache_path),
            "cache_mtime": None,
            "cache_size_mb": None,
            "default_out": str(default_out),
            "platforms": [],
        }

    stat = cache_path.stat()
    mtime_iso = dt.datetime.fromtimestamp(stat.st_mtime, tz=dt.timezone.utc).astimezone().strftime(
        "%Y-%m-%d %H:%M %Z"
    )
    size_mb = round(stat.st_size / (1024 * 1024), 1)
    pmap = load_platform_map()
    by_name_lower = {k.lower(): v for k, v in pmap.get("by_launchbox_name", {}).items()}
    available = read_available_platforms(cache_path)

    platforms = []
    for name in available:
        slug = by_name_lower.get(name.lower())
        platforms.append(
            {
                "name": name,
                "slug": slug or name.lower().replace(" ", "-"),
                "mapped": slug is not None,
            }
        )

    return {
        "ok": True,
        "cache_exists": True,
        "cache_path": str(cache_path),
        "cache_mtime": mtime_iso,
        "cache_size_mb": size_mb,
        "default_out": str(default_out),
        "platforms": platforms,
    }


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    cache_path: Path = DEFAULT_CACHE_PATH,
    default_out: Path | None = None,
) -> ThreadingHTTPServer:
    resolved_out = (default_out or Path.cwd()).resolve()
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep terminal quiet during normal runs/tests unless overridden.
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length_hdr = self.headers.get("Content-Length", "0")
            try:
                length = int(length_hdr)
            except ValueError as exc:
                raise ValueError("Invalid Content-Length header.") from exc
            if length < 0 or length > MAX_BODY_BYTES:
                raise ValueError("Request body too large.")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object.")
            return data

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                if not INDEX_HTML_PATH.exists():
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"ok": False, "error": "web/index.html not found."}
                    )
                    return
                html = INDEX_HTML_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html)
                return

            if path == "/api/platforms":
                try:
                    payload = _build_platforms_payload(cache_path, resolved_out)
                except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {
                            "ok": False,
                            "error": f"Cached Metadata.zip is corrupt ({exc}). Click Refresh Metadata to re-download.",
                        },
                    )
                    return
                self._send_json(HTTPStatus.OK, payload)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found."})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/api/refresh":
                try:
                    with lock:
                        ensure_metadata_zip(cache_path, refresh=True)
                    payload = _build_platforms_payload(cache_path, resolved_out)
                except Exception as exc:  # noqa: BLE001
                    self._send_json(
                        HTTPStatus.BAD_GATEWAY,
                        {"ok": False, "error": f"Failed to download Metadata.zip: {exc}"},
                    )
                    return
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/generate":
                try:
                    body = self._read_json_body()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return

                raw_platforms = body.get("platforms")
                if not isinstance(raw_platforms, list) or not raw_platforms:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"ok": False, "error": "Select at least one platform."},
                    )
                    return

                ext_raw = str(body.get("ext") or ".dummy")
                allow_archive = bool(body.get("allow_archive_ext", False))
                try:
                    ext = validate_extension(ext_raw, allow_archive=allow_archive)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return

                out_dir_raw = str(body.get("out_dir") or "").strip()
                out_dir = Path(out_dir_raw).expanduser() if out_dir_raw else resolved_out
                dry_run = bool(body.get("dry_run", False))
                rt_raw = body.get("release_types")
                release_types: set[str] | None = None
                if isinstance(rt_raw, list) and len(rt_raw) > 0:
                    release_types = {str(x) for x in rt_raw}

                if not cache_path.exists():
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {
                            "ok": False,
                            "error": "Metadata.zip is not cached yet. Click Download Metadata first.",
                        },
                    )
                    return

                try:
                    pmap = load_platform_map()
                    avail_set = set(read_available_platforms(cache_path))
                    targets: dict[str, str] = {}
                    warnings: list[str] = []
                    for q in raw_platforms:
                        lb_name, slug, is_mapped = resolve_platform(str(q), avail_set, pmap)
                        if not is_mapped:
                            warnings.append(
                                f"{lb_name} is unmapped in RomM; using fallback folder '{slug}'."
                            )
                        targets[lb_name] = slug

                    with lock:
                        stats = generate_dummy_files(
                            zip_path=cache_path,
                            target_platforms=targets,
                            out_dir=out_dir,
                            ext=ext,
                            release_types=release_types,
                            dry_run=dry_run,
                        )
                except (ValueError, zipfile.BadZipFile, KeyError, ET.ParseError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return

                results = []
                total_created = 0
                for lb_name, slug in targets.items():
                    st = stats[lb_name]
                    total_created += st["created"]
                    results.append(
                        {
                            "platform": lb_name,
                            "slug": slug,
                            **st,
                        }
                    )

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "dry_run": dry_run,
                        "out_dir": str(out_dir.resolve()),
                        "total_created": total_created,
                        "results": results,
                        "warnings": warnings,
                    },
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found."})

    return ThreadingHTTPServer((host, port), Handler)


def serve_web_ui(
    port: int = 8765,
    cache_path: Path = DEFAULT_CACHE_PATH,
    default_out: Path | None = None,
    open_browser: bool = True,
) -> int:
    server = create_server(
        host="127.0.0.1",
        port=port,
        cache_path=cache_path,
        default_out=default_out,
    )
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"RomM LaunchBox Dummy GUI running at {url} (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch the local browser GUI for romm-launchbox-dummy.")
    parser.add_argument("--port", type=int, default=8765, help="Port to bind on 127.0.0.1 (default: 8765).")
    parser.add_argument("--out", type=Path, default=Path("."), help="Default output directory (default: cwd).")
    parser.add_argument(
        "--metadata-zip",
        type=Path,
        default=DEFAULT_CACHE_PATH,
        help=f"Path to cached Metadata.zip (default: {DEFAULT_CACHE_PATH}).",
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the browser.")
    args = parser.parse_args(argv)
    return serve_web_ui(
        port=args.port,
        cache_path=args.metadata_zip,
        default_out=args.out,
        open_browser=not args.no_browser,
    )


if __name__ == "__main__":
    raise SystemExit(main())
