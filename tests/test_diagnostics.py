import importlib
import io
import unittest
from unittest.mock import patch
from urllib.error import URLError

runtime = importlib.import_module("framecut.diagnostics")


class DiagnosticsTests(unittest.TestCase):
    @patch.object(runtime, "build_opener")
    @patch.object(runtime, "_tk_status", return_value="Tk: available")
    @patch.object(runtime, "_installed")
    @patch.object(runtime, "_command")
    def test_diagnostics_reports_dependency_problems_without_network(
        self, command, installed, tk_status, opener
    ):
        installed.side_effect = lambda name: {"yt-dlp": "2026.1.1"}.get(name)
        commands = {
            ("node", "--version"): ("v22.17.9", None),
            ("ffmpeg", "-version"): ("ffmpeg version test\nbuild info", None),
            ("ffmpeg", "-hide_banner", "-encoders"): (" V....D libx264    H.264\n", None),
            ("ffprobe", "-version"): ("", "not found on PATH"),
        }
        command.side_effect = lambda *args: commands[args]
        result = runtime.diagnostics()
        self.assertIn("is older than the pinned", result)
        self.assertIn("yt-dlp-ejs: missing", result)
        self.assertIn("v22.17.9 is too old", result)
        self.assertIn("FFmpeg encoders missing: aac", result)
        self.assertIn("ffprobe: not found on PATH", result)
        opener.assert_not_called()

    @patch.object(runtime, "_command", return_value=("v22.18.0\n", None))
    def test_node_minimum_is_inclusive(self, command):
        self.assertEqual(runtime._node_status(), "Node.js: v22.18.0")

    @patch.object(runtime, "build_opener")
    @patch.object(runtime, "_installed", return_value="2026.9.30")
    def test_release_lookup_compares_numeric_versions(self, installed, opener):
        open_url = opener.return_value.open
        open_url.return_value = io.BytesIO(b'{"info":{"version":"2026.10.1"}}')
        self.assertIn("newer yt-dlp release (2026.10.1)", runtime.check_latest())
        open_url.assert_called_once_with("https://pypi.org/pypi/yt-dlp/json", timeout=5)

    @patch.object(runtime, "build_opener")
    @patch.object(runtime, "_installed", return_value="2026.12.12")
    def test_release_lookup_handles_unavailable_or_unexpected_response(self, installed, opener):
        open_url = opener.return_value.open
        open_url.side_effect = URLError("offline")
        self.assertIn("Could not check", runtime.check_latest())
        open_url.side_effect = None
        open_url.return_value = io.BytesIO(b'{"info":{"version":null}}')
        self.assertIn("Could not check", runtime.check_latest())
