#!/usr/bin/env python3
"""Generate 0-byte LaunchBox-tagged dummy ROM folders for RomM."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

METADATA_ZIP_URL = "https://gamesdb.launchbox-app.com/Metadata.zip"
DEFAULT_CACHE_PATH = Path.home() / ".cache" / "romm-launchbox-dummy" / "Metadata.zip"
ARCHIVE_EXTENSIONS = frozenset({".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz"})
DEFAULT_MAP_PATH = Path(__file__).resolve().parent / "platform_map.json"
MAX_FILENAME_BYTES = 255

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_ILLEGAL_RE = re.compile(r'[/\\?*"<>|]+')
_WHITESPACE_RE = re.compile(r"\s+")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_VALID_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def validate_slug(slug: str) -> str:
    cleaned = slug.strip()
    if not cleaned or cleaned in {".", ".."} or not _VALID_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Invalid platform slug {slug!r}: must be a single folder name using letters, "
            "digits, '.', '_', or '-' (no path separators or leading dots)."
        )
    return cleaned


def validate_extension(ext: str, allow_archive: bool = False) -> str:
    cleaned = ext.strip()
    if not cleaned:
        raise ValueError("Extension must not be empty.")
    if not cleaned.startswith("."):
        cleaned = f".{cleaned}"
    if "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        raise ValueError(f"Invalid extension: {ext!r}")
    if not allow_archive and cleaned.lower() in ARCHIVE_EXTENSIONS:
        raise ValueError(
            f"Archive extension {cleaned!r} triggers RomM's archive inspector on 0-byte files. "
            "Use a non-archive extension like '.dummy' or pass --allow-archive-ext."
        )
    return cleaned


def _sanitize_title(title: str) -> str:
    s = _CONTROL_RE.sub("", title)
    s = s.replace(":", " - ")
    s = _ILLEGAL_RE.sub(" ", s)
    s = _WHITESPACE_RE.sub(" ", s).strip()
    s = s.strip(". ")
    return s or "Untitled"


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    # Pop characters until UTF-8 byte length fits cleanly
    chars = list(text)
    while chars and len("".join(chars).encode("utf-8")) > max_bytes:
        chars.pop()
    return "".join(chars).rstrip(". ")


def build_dummy_filename(title: str, database_id: str, ext: str = ".dummy") -> str:
    ext = validate_extension(ext, allow_archive=True)
    if not database_id.isdigit():
        raise ValueError(f"Invalid LaunchBox DatabaseID: {database_id!r}")
    suffix = f" (launchbox-{database_id}){ext}"
    suffix_bytes = len(suffix.encode("utf-8"))
    max_title_bytes = MAX_FILENAME_BYTES - suffix_bytes
    if max_title_bytes <= 0:
        raise ValueError(f"Filename suffix {suffix!r} exceeds {MAX_FILENAME_BYTES} bytes.")
    clean = _truncate_utf8(_sanitize_title(title), max_title_bytes) or "Untitled"
    return f"{clean}{suffix}"


def load_platform_map(map_path: Path | None = None) -> dict[str, dict[str, str]]:
    path = map_path or DEFAULT_MAP_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def _slugify(name: str) -> str:
    return _SLUG_RE.sub("-", name.lower()).strip("-") or "unknown"


def resolve_platform(
    query: str,
    available_lb_platforms: set[str],
    platform_map: dict[str, dict[str, str]],
    slug_override: str | None = None,
) -> tuple[str, str, bool]:
    """Resolve a user platform query (RomM slug or LaunchBox name) to (lb_name, slug, is_mapped)."""
    if slug_override is not None:
        slug_override = validate_slug(slug_override)
    by_name = platform_map.get("by_launchbox_name", {})
    by_slug = platform_map.get("by_slug", {})

    q_lower = query.strip().lower()
    avail_lower = {p.lower(): p for p in available_lb_platforms}
    slug_lower = {s.lower(): (s, n) for s, n in by_slug.items()}
    name_lower = {n.lower(): (n, s) for n, s in by_name.items()}

    # 1. Exact RomM slug match
    if q_lower in slug_lower:
        slug, lb_name = slug_lower[q_lower]
        actual_lb = avail_lower.get(lb_name.lower())
        if actual_lb is None:
            raise ValueError(
                f"RomM slug {query!r} maps to LaunchBox platform {lb_name!r}, "
                "which was not found in Metadata.zip."
            )
        return actual_lb, (slug_override or slug), True

    # 2. Exact LaunchBox platform name match (mapped)
    if q_lower in name_lower:
        lb_name, slug = name_lower[q_lower]
        actual_lb = avail_lower.get(lb_name.lower())
        if actual_lb is None:
            raise ValueError(f"LaunchBox platform {lb_name!r} was not found in Metadata.zip.")
        return actual_lb, (slug_override or slug), True

    # 3. Exact LaunchBox platform name match (unmapped in RomM)
    if q_lower in avail_lower:
        actual_lb = avail_lower[q_lower]
        if slug_override:
            return actual_lb, slug_override, True
        return actual_lb, _slugify(actual_lb), False

    raise ValueError(
        f"Unknown platform {query!r}. Use --list-platforms to see available LaunchBox platforms and RomM slugs."
    )


def read_available_platforms(zip_path: Path) -> list[str]:
    """Read sorted LaunchBox platform names from Platforms.xml inside Metadata.zip."""
    platforms: set[str] = set()
    with zipfile.ZipFile(zip_path) as zf:
        with zf.open("Platforms.xml") as f:
            for _event, elem in ET.iterparse(f, events=("end",)):
                if elem.tag == "Platform":
                    name = (elem.findtext("Name") or "").strip()
                    if name:
                        platforms.add(name)
                    elem.clear()
    return sorted(platforms)


def generate_dummy_files(
    zip_path: Path,
    target_platforms: dict[str, str],
    out_dir: Path,
    ext: str = ".dummy",
    release_types: set[str] | None = None,
    dry_run: bool = False,
) -> dict[str, dict[str, int]]:
    """Stream Metadata.xml and emit 0-byte LaunchBox-tagged dummy files per target platform."""
    ext = validate_extension(ext, allow_archive=True)
    normalized_rt = {rt.strip().lower() for rt in release_types} if release_types else None

    stats: dict[str, dict[str, int]] = {
        plat: {
            "created": 0,
            "skipped_malformed": 0,
            "skipped_duplicate": 0,
            "filtered_out": 0,
        }
        for plat in target_platforms
    }
    seen_ids: dict[str, set[str]] = {plat: set() for plat in target_platforms}
    created_dirs: set[Path] = set()

    with zipfile.ZipFile(zip_path) as zf:
        with zf.open("Metadata.xml") as f:
            for _event, elem in ET.iterparse(f, events=("end",)):
                tag = elem.tag
                if tag == "Game":
                    plat = (elem.findtext("Platform") or "").strip()
                    if plat in target_platforms:
                        name = (elem.findtext("Name") or "").strip()
                        db_id = (elem.findtext("DatabaseID") or "").strip()
                        if not name or not db_id or not db_id.isdigit():
                            stats[plat]["skipped_malformed"] += 1
                        elif db_id in seen_ids[plat]:
                            stats[plat]["skipped_duplicate"] += 1
                        else:
                            seen_ids[plat].add(db_id)
                            rt = (elem.findtext("ReleaseType") or "").strip().lower()
                            if normalized_rt is not None and rt not in normalized_rt:
                                stats[plat]["filtered_out"] += 1
                            else:
                                filename = build_dummy_filename(name, db_id, ext)
                                if not dry_run:
                                    plat_dir = out_dir / target_platforms[plat]
                                    if plat_dir not in created_dirs:
                                        plat_dir.mkdir(parents=True, exist_ok=True)
                                        created_dirs.add(plat_dir)
                                    dest = plat_dir / filename
                                    if not (dest.exists() and dest.stat().st_size > 0):
                                        dest.touch(exist_ok=True)
                                stats[plat]["created"] += 1
                    elem.clear()
                elif tag in ("GameImage", "GameAlternateName"):
                    elem.clear()

    return stats


def ensure_metadata_zip(
    cache_path: Path = DEFAULT_CACHE_PATH,
    refresh: bool = False,
    url: str = METADATA_ZIP_URL,
) -> Path:
    """Return path to cached Metadata.zip, downloading atomically if missing or refresh=True."""
    if cache_path.exists() and not refresh:
        return cache_path
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = cache_path.with_suffix(cache_path.suffix + ".part")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "romm-launchbox-dummy/1.0"})
        with urllib.request.urlopen(req) as resp, part_path.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
        with zipfile.ZipFile(part_path) as zf:
            names = set(zf.namelist())
            for required in ("Platforms.xml", "Metadata.xml"):
                if required not in names:
                    raise zipfile.BadZipFile(
                        f"Downloaded archive is missing {required}."
                    )
        os.replace(part_path, cache_path)
    except BaseException:
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        raise
    return cache_path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Generate 0-byte LaunchBox-tagged dummy ROM folders for RomM "
            "(<out>/<platform_slug>/<Title> (launchbox-<DatabaseID>).dummy)."
        )
    )
    parser.add_argument(
        "platforms",
        nargs="*",
        help="One or more LaunchBox platform names, RomM slugs (e.g. dc, snes), or 'all'.",
    )
    parser.add_argument(
        "--list-platforms",
        nargs="?",
        const="",
        metavar="QUERY",
        help="List LaunchBox platforms and their RomM slugs (optional substring filter).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("."),
        help="Output root directory (default: current working directory).",
    )
    parser.add_argument(
        "--ext",
        default=".dummy",
        help="File extension for 0-byte dummy files (default: .dummy).",
    )
    parser.add_argument(
        "--allow-archive-ext",
        action="store_true",
        help="Allow archive extensions like .zip/.7z (not recommended for RomM).",
    )
    parser.add_argument(
        "--slug",
        default=None,
        help="Override the output RomM folder slug (only valid when requesting a single platform).",
    )
    parser.add_argument(
        "--release-types",
        nargs="+",
        default=None,
        help="Optional ReleaseType filter (default: include ALL games, including unreleased/hacks).",
    )
    parser.add_argument(
        "--metadata-zip",
        type=Path,
        default=DEFAULT_CACHE_PATH,
        help=f"Path to cached Metadata.zip (default: {DEFAULT_CACHE_PATH}).",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Re-download Metadata.zip even if cached.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and report counts without creating folders or files.",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Launch the local browser GUI (127.0.0.1) instead of running in CLI mode.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for --web mode (default: 8765).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the browser in --web mode.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.web:
        from web_ui import serve_web_ui

        return serve_web_ui(
            port=args.port,
            cache_path=args.metadata_zip,
            default_out=args.out,
            open_browser=not args.no_browser,
        )

    if args.list_platforms is None and not args.platforms:
        parser.error("Provide one or more platform names/slugs (or 'all'), or use --list-platforms.")

    try:
        ext = validate_extension(args.ext, allow_archive=args.allow_archive_ext)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.slug is not None:
        if len(args.platforms) != 1 or args.platforms[0].lower() == "all":
            print("Error: --slug can only be used with a single named platform.", file=sys.stderr)
            return 2
        try:
            args.slug = validate_slug(args.slug)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

    try:
        zip_path = ensure_metadata_zip(args.metadata_zip, refresh=args.refresh)
        platform_map = load_platform_map()
        available = read_available_platforms(zip_path)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        print(
            f"Error: Metadata.zip at {args.metadata_zip} is invalid or corrupt ({exc}). "
            "Re-run with --refresh to re-download.",
            file=sys.stderr,
        )
        return 2
    avail_set = set(available)

    if args.list_platforms is not None:
        q = args.list_platforms.strip().lower()
        by_name = platform_map.get("by_launchbox_name", {})
        count = 0
        for name in available:
            slug = by_name.get(name, "(unmapped)")
            if not q or q in name.lower() or q in slug.lower():
                print(f"{slug:<26} {name}")
                count += 1
        print(f"\nTotal: {count} platform(s)")
        return 0

    targets: dict[str, str] = {}
    if len(args.platforms) == 1 and args.platforms[0].lower() == "all":
        by_name_lower = {
            k.lower(): v for k, v in platform_map.get("by_launchbox_name", {}).items()
        }
        skipped_unmapped: list[str] = []
        for name in available:
            slug = by_name_lower.get(name.lower())
            if slug:
                targets[name] = slug
            else:
                skipped_unmapped.append(name)
        if skipped_unmapped:
            print(
                f"Note: skipped {len(skipped_unmapped)} unmapped LaunchBox platform(s) in 'all' mode "
                "(pass them explicitly with --slug to include).",
                file=sys.stderr,
            )
    else:
        for query in args.platforms:
            try:
                lb_name, slug, is_mapped = resolve_platform(
                    query, avail_set, platform_map, slug_override=args.slug
                )
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
            if not is_mapped:
                print(
                    f"Warning: {lb_name!r} is unmapped in RomM's LaunchBox table; "
                    f"using fallback folder '{slug}' (override with --slug if needed).",
                    file=sys.stderr,
                )
            targets[lb_name] = slug

    release_types = set(args.release_types) if args.release_types else None
    stats = generate_dummy_files(
        zip_path=zip_path,
        target_platforms=targets,
        out_dir=args.out,
        ext=ext,
        release_types=release_types,
        dry_run=args.dry_run,
    )

    mode = "DRY RUN" if args.dry_run else "DONE"
    total_created = 0
    for lb_name, slug in targets.items():
        st = stats[lb_name]
        total_created += st["created"]
        extras = []
        if st["filtered_out"]:
            extras.append(f"filtered={st['filtered_out']}")
        if st["skipped_duplicate"]:
            extras.append(f"dup={st['skipped_duplicate']}")
        if st["skipped_malformed"]:
            extras.append(f"malformed={st['skipped_malformed']}")
        extra_str = f" ({', '.join(extras)})" if extras else ""
        print(f"[{mode}] {slug}/ <- {lb_name}: {st['created']} files{extra_str}")

    print(f"Total: {total_created} dummy file(s) across {len(targets)} platform(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
