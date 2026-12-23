import contextlib
import io
import json
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLE_PLATFORMS_XML = """<?xml version="1.0" standalone="yes"?>
<LaunchBox>
  <Platform><Name>Sega Dreamcast</Name></Platform>
  <Platform><Name>Nintendo 64</Name></Platform>
  <Platform><Name>Custom Console 2000</Name></Platform>
</LaunchBox>
"""

SAMPLE_METADATA_XML = """<?xml version="1.0" standalone="yes"?>
<LaunchBox>
  <Game>
    <Name>Crazy Taxi</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>10587</DatabaseID>
    <ReleaseType>Released</ReleaseType>
  </Game>
  <Game>
    <Name>2D House of Terror</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>141531</DatabaseID>
    <ReleaseType>Homebrew</ReleaseType>
  </Game>
  <Game>
    <Name>Half-Life</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>20001</DatabaseID>
    <ReleaseType>Unreleased</ReleaseType>
  </Game>
  <Game>
    <Name>Sonic: DX Hack</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>20002</DatabaseID>
    <ReleaseType>ROM Hack</ReleaseType>
  </Game>
  <Game>
    <Name>Untagged Mystery</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>20003</DatabaseID>
  </Game>
  <Game>
    <Name>Crazy Taxi</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>10587</DatabaseID>
    <ReleaseType>Released</ReleaseType>
  </Game>
  <Game>
    <Name>Missing ID Game</Name>
    <Platform>Sega Dreamcast</Platform>
  </Game>
  <Game>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>20004</DatabaseID>
  </Game>
  <Game>
    <Name>Super Mario 64</Name>
    <Platform>Nintendo 64</Platform>
    <DatabaseID>1</DatabaseID>
    <ReleaseType>Released</ReleaseType>
  </Game>
  <GameImage><DatabaseID>10587</DatabaseID></GameImage>
  <GameAlternateName><DatabaseID>10587</DatabaseID></GameAlternateName>
</LaunchBox>
"""


def _write_sample_zip(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Platforms.xml", SAMPLE_PLATFORMS_XML)
        zf.writestr("Metadata.xml", SAMPLE_METADATA_XML)
    return path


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


class TestFilenameAndPlatformResolution(unittest.TestCase):
    def test_sanitize_illegal_chars(self):
        from romm_launchbox_dummy import build_dummy_filename

        result = build_dummy_filename('18 Wheeler: American / Pro? "Trucker"*...', "10587")
        self.assertEqual(result, "18 Wheeler - American Pro Trucker (launchbox-10587).dummy")
        for ch in '/\\:?*"<>|':
            self.assertNotIn(ch, result)

    def test_truncate_overlong_utf8_title(self):
        from romm_launchbox_dummy import build_dummy_filename

        title = "あ" * 120
        result = build_dummy_filename(title, "999")
        self.assertLessEqual(len(result.encode("utf-8")), 255)
        self.assertTrue(result.endswith(" (launchbox-999).dummy"))

    def test_reject_archive_extensions(self):
        from romm_launchbox_dummy import validate_extension

        with self.assertRaises(ValueError):
            validate_extension(".zip")
        with self.assertRaises(ValueError):
            validate_extension("7z")
        self.assertEqual(validate_extension("dummy"), ".dummy")
        self.assertEqual(validate_extension(".chd"), ".chd")
        self.assertEqual(validate_extension(".zip", allow_archive=True), ".zip")

    def test_resolve_by_slug_and_name_case_insensitive(self):
        from romm_launchbox_dummy import load_platform_map, resolve_platform

        pmap = load_platform_map()
        avail = {"Sega Dreamcast", "Nintendo 64"}
        self.assertEqual(resolve_platform("dc", avail, pmap), ("Sega Dreamcast", "dc", True))
        self.assertEqual(
            resolve_platform("sega dreamcast", avail, pmap), ("Sega Dreamcast", "dc", True)
        )

    def test_resolve_unmapped_platform_fallback_and_override(self):
        from romm_launchbox_dummy import load_platform_map, resolve_platform

        pmap = load_platform_map()
        avail = {"Custom Console 2000"}
        self.assertEqual(
            resolve_platform("Custom Console 2000", avail, pmap),
            ("Custom Console 2000", "custom-console-2000", False),
        )
        self.assertEqual(
            resolve_platform("Custom Console 2000", avail, pmap, slug_override="my-slug"),
            ("Custom Console 2000", "my-slug", True),
        )


class TestStreamingAndEmit(unittest.TestCase):
    def test_default_emits_all_release_types_and_counts_skips(self):
        from romm_launchbox_dummy import generate_dummy_files, read_available_platforms

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = _write_sample_zip(tmp_path / "Metadata.zip")
            self.assertEqual(
                read_available_platforms(zpath),
                ["Custom Console 2000", "Nintendo 64", "Sega Dreamcast"],
            )

            out_dir = tmp_path / "out"
            stats = generate_dummy_files(zpath, {"Sega Dreamcast": "dc"}, out_dir)
            self.assertEqual(
                stats["Sega Dreamcast"],
                {
                    "created": 5,
                    "skipped_malformed": 2,
                    "skipped_duplicate": 1,
                    "filtered_out": 0,
                },
            )
            dc_dir = out_dir / "dc"
            files = sorted(p.name for p in dc_dir.iterdir())
            self.assertEqual(
                files,
                [
                    "2D House of Terror (launchbox-141531).dummy",
                    "Crazy Taxi (launchbox-10587).dummy",
                    "Half-Life (launchbox-20001).dummy",
                    "Sonic - DX Hack (launchbox-20002).dummy",
                    "Untagged Mystery (launchbox-20003).dummy",
                ],
            )
            for p in dc_dir.iterdir():
                self.assertEqual(p.stat().st_size, 0)
            self.assertFalse((out_dir / "n64").exists())

    def test_release_types_filter(self):
        from romm_launchbox_dummy import generate_dummy_files

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = _write_sample_zip(tmp_path / "Metadata.zip")
            out_dir = tmp_path / "out"
            stats = generate_dummy_files(
                zpath,
                {"Sega Dreamcast": "dc"},
                out_dir,
                release_types={"released"},
            )
            self.assertEqual(stats["Sega Dreamcast"]["created"], 1)
            self.assertEqual(stats["Sega Dreamcast"]["filtered_out"], 4)
            files = [p.name for p in (out_dir / "dc").iterdir()]
            self.assertEqual(files, ["Crazy Taxi (launchbox-10587).dummy"])

    def test_dry_run_creates_no_files(self):
        from romm_launchbox_dummy import generate_dummy_files

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = _write_sample_zip(tmp_path / "Metadata.zip")
            out_dir = tmp_path / "out"
            stats = generate_dummy_files(
                zpath, {"Sega Dreamcast": "dc"}, out_dir, dry_run=True
            )
            self.assertEqual(stats["Sega Dreamcast"]["created"], 5)
            self.assertFalse((out_dir / "dc").exists())


class TestCacheAndCLI(unittest.TestCase):
    def test_atomic_download_leaves_no_corrupt_cache_on_error(self):
        from romm_launchbox_dummy import ensure_metadata_zip

        class FailingResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n=-1):
                raise OSError("network interrupted")

        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "Metadata.zip"
            with mock.patch("urllib.request.urlopen", return_value=FailingResponse()):
                with self.assertRaises(OSError):
                    ensure_metadata_zip(cache_path, refresh=True)
            self.assertFalse(cache_path.exists())
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_cli_list_platforms(self):
        from romm_launchbox_dummy import main

        with tempfile.TemporaryDirectory() as tmp:
            zpath = _write_sample_zip(Path(tmp) / "Metadata.zip")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                rc = main(["--metadata-zip", str(zpath), "--list-platforms", "dreamcast"])
            self.assertEqual(rc, 0)
            output = stdout.getvalue()
            self.assertIn("Sega Dreamcast", output)
            self.assertIn("dc", output)

    def test_cli_generate_and_unmapped_warning(self):
        from romm_launchbox_dummy import main

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = _write_sample_zip(tmp_path / "Metadata.zip")
            out_dir = tmp_path / "out"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                rc = main(
                    [
                        "--metadata-zip",
                        str(zpath),
                        "--out",
                        str(out_dir),
                        "dc",
                        "Custom Console 2000",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(list((out_dir / "dc").iterdir())), 5)
            self.assertIn("unmapped", stderr.getvalue().lower())


class TestReviewFixes(unittest.TestCase):
    def test_slug_rejects_path_traversal_and_separators(self):
        from romm_launchbox_dummy import load_platform_map, resolve_platform

        pmap = load_platform_map()
        avail = {"Sega Dreamcast"}
        for bad_slug in ("/tmp/escaped", "../../escaped", "a/b", "a\\b", ".", "..", "   "):
            with self.subTest(bad_slug=bad_slug):
                with self.assertRaises(ValueError):
                    resolve_platform("dc", avail, pmap, slug_override=bad_slug)

    def test_leading_dots_stripped_to_avoid_hidden_dotfiles(self):
        from romm_launchbox_dummy import build_dummy_filename

        result = build_dummy_filename(".hack//Infection", "12345")
        self.assertFalse(result.startswith("."))
        self.assertEqual(result, "hack Infection (launchbox-12345).dummy")

    def test_non_numeric_database_id_counted_as_malformed(self):
        from romm_launchbox_dummy import generate_dummy_files

        xml = """<?xml version="1.0"?>
<LaunchBox>
  <Game>
    <Name>Bad Slash ID</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>123/456</DatabaseID>
  </Game>
  <Game>
    <Name>Alpha ID</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>abc</DatabaseID>
  </Game>
  <Game>
    <Name>Good Game</Name>
    <Platform>Sega Dreamcast</Platform>
    <DatabaseID>999</DatabaseID>
  </Game>
</LaunchBox>
"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = tmp_path / "Metadata.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("Platforms.xml", SAMPLE_PLATFORMS_XML)
                zf.writestr("Metadata.xml", xml)
            out_dir = tmp_path / "out"
            stats = generate_dummy_files(zpath, {"Sega Dreamcast": "dc"}, out_dir)
            self.assertEqual(stats["Sega Dreamcast"]["created"], 1)
            self.assertEqual(stats["Sega Dreamcast"]["skipped_malformed"], 2)

    def test_corrupt_download_does_not_poison_cache(self):
        from romm_launchbox_dummy import ensure_metadata_zip, main

        class HtmlErrorResponse:
            def __init__(self):
                self._done = False

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n=-1):
                if self._done:
                    return b""
                self._done = True
                return b"<html>502 Bad Gateway</html>"

        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "Metadata.zip"
            with mock.patch("urllib.request.urlopen", return_value=HtmlErrorResponse()):
                with self.assertRaises(zipfile.BadZipFile):
                    ensure_metadata_zip(cache_path, refresh=True)
            self.assertFalse(cache_path.exists())
            self.assertEqual(list(Path(tmp).iterdir()), [])

            # Also verify main() reports a clean error on an already-corrupt cached zip
            cache_path.write_bytes(b"not a zip")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                rc = main(["--metadata-zip", str(cache_path), "dc"])
            self.assertEqual(rc, 2)
            self.assertIn("--refresh", stderr.getvalue())

    def test_all_mode_case_insensitive_and_warns_on_unmapped(self):
        from romm_launchbox_dummy import main

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = tmp_path / "Metadata.zip"
            plats_xml = """<?xml version="1.0"?>
<LaunchBox>
  <Platform><Name>sega dreamcast</Name></Platform>
  <Platform><Name>Custom Console 2000</Name></Platform>
</LaunchBox>
"""
            meta_xml = """<?xml version="1.0"?>
<LaunchBox>
  <Game>
    <Name>Crazy Taxi</Name>
    <Platform>sega dreamcast</Platform>
    <DatabaseID>10587</DatabaseID>
  </Game>
</LaunchBox>
"""
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("Platforms.xml", plats_xml)
                zf.writestr("Metadata.xml", meta_xml)
            out_dir = tmp_path / "out"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                rc = main(["--metadata-zip", str(zpath), "--out", str(out_dir), "all"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(list((out_dir / "dc").iterdir())), 1)
            self.assertIn("unmapped", stderr.getvalue().lower())


if __name__ == "__main__":
    unittest.main()
