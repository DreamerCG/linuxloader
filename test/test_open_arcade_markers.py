import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE = (
    Path(__file__).resolve().parents[1]
    / "system" / "dcg" / "configgen" / "dcg_launch" / "gamescope_options.py"
)
spec = importlib.util.spec_from_file_location("gamescope_options", MODULE)
assert spec is not None and spec.loader is not None
options = importlib.util.module_from_spec(spec)
spec.loader.exec_module(options)


class OpenArcadeMarkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.overlays = root / "overlays"
        self.squashfs = root / "squashfs"
        self.rom = self.overlays / "Orange County Choppers Pinball"
        self.source = self.squashfs / self.rom.name
        self.rom.mkdir(parents=True)
        self.source.mkdir(parents=True)
        self.loader = root / "loader"
        profiles = self.loader / "systemprofiles" / "linuxloader"
        profiles.mkdir(parents=True)
        (profiles / "occ-pinball.yaml").write_text(
            "name: Orange County Choppers Pinball\ngamescope:\n  args: [-f]\n"
        )
        self.patchers = (
            patch.object(options, "OVERLAYS_DIR", self.overlays),
            patch.object(options, "SQUASHFS_DIR", self.squashfs),
            patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}),
        )
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def settings(self):
        return options.open_arcade_gamescope(
            {}, self.rom, "lindbergh", self.loader, {"width": 1920, "height": 1080},
        )

    def test_squashfs_marker_used_without_modifying_duplicate_overlay_markers(self):
        source = self.source / "occ-pinball.linuxloader"
        source.write_bytes(b"original executable")
        original = self.rom / source.name
        duplicate = self.rom / "orange-county-choppers-pinball.linuxloader"
        original.write_bytes(b"game")
        duplicate.write_bytes(b"other executable")

        self.assertEqual(self.settings(), {"enabled": True, "args": ["--backend", "sdl", "-f"]})
        self.assertEqual(source.read_bytes(), b"original executable")
        self.assertEqual(original.read_bytes(), b"game")
        self.assertEqual(duplicate.read_bytes(), b"other executable")

    def test_ambiguous_source_is_left_to_loader_without_guessing_a_profile(self):
        (self.source / "occ-pinball.linuxloader").write_bytes(b"first")
        (self.source / "other.linuxloader").write_bytes(b"second")
        overlay_marker = self.rom / "occ-pinball.linuxloader"
        overlay_marker.write_bytes(b"game")

        with self.assertLogs(options.__name__, level="WARNING") as logs:
            self.assertEqual(self.settings(), {})
        self.assertIn("Multiple arcade loader markers", "\n".join(logs.output))
        self.assertEqual(overlay_marker.read_bytes(), b"game")

    def test_ambiguous_overlay_without_squashfs_is_left_unchanged(self):
        self.source.rmdir()
        first = self.rom / "occ-pinball.linuxloader"
        second = self.rom / "other.linuxloader"
        first.write_bytes(b"game")
        second.write_bytes(b"other executable")

        with self.assertLogs(options.__name__, level="WARNING"):
            self.assertEqual(self.settings(), {})
        self.assertEqual(first.read_bytes(), b"game")
        self.assertEqual(second.read_bytes(), b"other executable")


if __name__ == "__main__":
    unittest.main()
