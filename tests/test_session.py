"""Exercise explicit sign-in using a mocked browser and synthetic profiles."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from framecut import session


class FirefoxSessionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(session, "TEMP_ROOT", self.root))
        self.launch_browser = self.enterContext(patch.object(session.subprocess, "Popen"))
        self.process = self.launch_browser.return_value
        self.process.poll.return_value = None
        self.session = session.FirefoxSession()

    def launch(self):
        self.session.launch()
        command = self.launch_browser.call_args.args[0]
        self.assertIn("-no-remote", command)
        self.assertIn("https://www.youtube.com/", command)
        profile = Path(command[command.index("-profile") + 1])
        self.assertEqual(profile.parent, self.root)
        self.assertTrue(profile.is_dir())
        self.assertEqual(profile.stat().st_mode & 0o777, 0o700)
        return profile

    def test_no_implicit_browser_access(self):
        self.assertFalse(self.session.running)
        with self.assertRaises(RuntimeError):
            self.session.options()
        self.session.close()
        self.launch_browser.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_profile_available_only_after_browser_exits(self):
        other = self.root / "other"
        other.mkdir()
        marker = other / "cookies.sqlite"
        marker.touch()
        profile = self.launch()
        self.assertNotEqual(profile, other)
        (profile / "cookies.sqlite").touch()
        self.assertTrue(self.session.running)
        with self.assertRaises(RuntimeError):
            self.session.options()
        with self.assertRaises(RuntimeError):
            self.session.close()
        with self.assertRaises(RuntimeError):
            self.session.launch()
        self.launch_browser.assert_called_once()
        self.assertTrue(profile.is_dir())

        self.process.poll.return_value = 0
        self.assertFalse(self.session.running)
        self.assertEqual(self.session.options(), {
            "cookiesfrombrowser": ("firefox", str(profile), None, "none"),
        })
        self.session.close()
        self.session.close()
        self.assertFalse(profile.exists())
        self.assertTrue(marker.is_file())
        with self.assertRaises(RuntimeError):
            self.session.options()

    def test_missing_database_never_falls_back_to_another_profile(self):
        other = self.root / "other"
        other.mkdir()
        (other / "cookies.sqlite").touch()
        self.launch()
        self.process.poll.return_value = 0
        with self.assertRaises(FileNotFoundError):
            self.session.options()
        self.session.close()

    def test_failed_launch_removes_temporary_profile(self):
        self.launch_browser.side_effect = FileNotFoundError("Firefox missing")
        with self.assertRaises((FileNotFoundError, RuntimeError)):
            self.session.launch()
        self.assertFalse(self.session.running)
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(RuntimeError):
            self.session.options()

    def test_linked_database_is_rejected_and_target_survives_cleanup(self):
        profile = self.launch()
        self.process.poll.return_value = 0
        outside = self.root / "outside.sqlite"
        outside.touch()
        (profile / "cookies.sqlite").symlink_to(outside)
        with self.assertRaises(RuntimeError):
            self.session.options()
        self.session.close()
        self.assertTrue(outside.is_file())
        self.assertFalse(profile.exists())

    def test_nested_database_is_rejected(self):
        profile = self.launch()
        self.process.poll.return_value = 0
        (profile / "cookies.sqlite").touch()
        nested = profile / "Profiles" / "other"
        nested.mkdir(parents=True)
        (nested / "cookies.sqlite").touch()
        with self.assertRaises(RuntimeError):
            self.session.options()
        self.session.close()

    def test_replaced_profile_survives_repeated_cleanup_attempts(self):
        profile = self.launch()
        self.process.poll.return_value = 0
        original = profile.rename(self.root / "original")
        profile.mkdir(mode=0o700)
        replacement = profile / "cookies.sqlite"
        replacement.touch()
        with self.assertRaises(RuntimeError):
            self.session.options()
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                self.session.close()
            self.assertTrue(replacement.is_file())
        profile.rename(self.root / "replacement")
        original.rename(profile)
        self.session.close()
        self.assertFalse(profile.exists())
