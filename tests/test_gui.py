"""Opt-in macOS desktop tests with fake inspect and save operations."""

import os
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from framecut.formats import Format
from framecut.service import Video
from framecut.ui import Framecut


@unittest.skipUnless(
    os.environ.get("FRAMECUT_GUI") == "1" and "CODEX_SANDBOX" not in os.environ,
    "Requires FRAMECUT_GUI=1 in an unsandboxed macOS desktop session",
)
class FramecutDesktopTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.destroyed = False
        self.root.bind("<Destroy>", self.on_destroy)
        self.addCleanup(self.close_root)
        self.app = Framecut(self.root)
        self.url = "https://www.youtube.com/watch?v=abcdefghijk"
        self.video = Video(self.url, "Test video", 125.5, [Format("1080+audio", "1080p")])
        self.app.url.set(self.url)

    def on_destroy(self, event):
        if event.widget is self.root:
            self.destroyed = True

    def close_root(self):
        if not self.destroyed:
            self.root.destroy()

    def pump_until(self, condition):
        deadline = time.monotonic() + 4
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(condition(), self.app.status.get())

    def load_video(self):
        with patch("framecut.ui.inspect_video", return_value=self.video) as inspect:
            self.app.load_button.invoke()
            self.assertTrue(self.app.busy)
            self.pump_until(lambda: not self.app.busy)
            inspect.assert_called_once_with(self.url)
        self.assertEqual(self.app.title.get(), "Test video")
        self.assertEqual(self.app.duration.get(), "2:05.5")
        self.assertEqual(self.app.quality.get(), "1080p")
        self.assertEqual(self.app.format_picker.current(), 0)

    def test_diagnostics_only_contacts_pypi_on_request(self):
        with patch("framecut.ui.diagnostics", return_value="Local tools ready"), \
                patch("framecut.ui.check_latest", return_value="Up to date") as latest:
            self.app.health.invoke()
            self.pump_until(lambda: not self.app.busy)
            latest.assert_not_called()
            dialog = next(w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel))
            button = next(w for w in dialog.winfo_children()
                          if w.winfo_class() == "TButton" and "PyPI" in w.cget("text"))
            button.invoke()
            self.pump_until(lambda: not self.app.busy)
            latest.assert_called_once()

    def test_direct_download_requires_selection_and_cleans_cache(self):
        from framecut.providers import Source
        link = "https://media.example.org/test.mp4"
        self.app.url.set(link)
        with tempfile.TemporaryDirectory() as cache:
            video = Video("", "Test recording", 10, [Format("local", "Original")],
                          Path(cache) / "source.mp4", tempfile.TemporaryDirectory(dir=cache))
            with patch("framecut.ui.stage", return_value=video) as transfer:
                self.app.load()
                self.pump_until(lambda: not self.app.busy)
                transfer.assert_not_called()
                dialog = next(w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel))
                button = next(w for w in dialog.winfo_children()
                              if w.winfo_class() == "TButton" and "Download" in w.cget("text"))
                button.invoke()
                self.pump_until(lambda: not self.app.busy)
                self.assertEqual(transfer.call_args.args[0], Source("test", "Direct file", link))
                self.assertIs(self.app.video, video)
                self.app.url.set("")
                self.assertFalse(Path(video.cache.name).exists())

    def test_authorization_is_separate_from_launch(self):
        with patch("framecut.ui.FirefoxSession") as factory, \
                patch("framecut.ui.messagebox.askokcancel", return_value=True), \
                patch("framecut.ui.messagebox.askyesno", return_value=True) as authorize:
            profile = factory.return_value
            self.app.account.invoke()
            profile.launch.assert_called_once()
            self.assertIsNone(self.app.session)
            profile.options.assert_not_called()
            profile.running = True
            self.app.account.invoke()
            authorize.assert_not_called()
            profile.running = False
            self.app.account.invoke()
            authorize.assert_called_once()
            self.assertIs(self.app.session, profile)
            with patch("framecut.ui.inspect_video", return_value=self.video) as inspect:
                self.app.load()
                self.pump_until(lambda: not self.app.busy)
                inspect.assert_called_once_with(self.url, session=profile)
            self.app.account.invoke()
            profile.close.assert_called_once()
            self.assertIsNone(self.app.session)
            self.assertIsNone(self.app.video)

    def test_decline_removes_profile_without_using_it(self):
        with patch("framecut.ui.FirefoxSession") as factory, \
                patch("framecut.ui.messagebox.askokcancel", return_value=True), \
                patch("framecut.ui.messagebox.askyesno", return_value=False):
            profile = factory.return_value
            profile.running = False
            self.app.account.invoke()
            self.app.account.invoke()
            profile.close.assert_called_once()
            profile.options.assert_not_called()
            self.assertIsNone(self.app.session)
            self.assertIsNone(self.app.profile)

    def test_open_local_file_resets_link(self):
        with patch("framecut.ui.filedialog.askopenfilename", return_value="sample.mp4"), \
                patch("framecut.ui.inspect_local", return_value=self.video) as inspect:
            self.app.local_button.invoke()
            self.pump_until(lambda: not self.app.busy)
            inspect.assert_called_once_with(Path("sample.mp4"))
        self.assertEqual(self.app.url.get(), "")
        self.assertIs(self.app.video, self.video)
        self.app.url.set(self.url)
        self.assertIsNone(self.app.video)

    def test_load_then_save_precise_clip(self):
        self.load_video()
        self.app.clip_radio.invoke()
        self.app.start.set("0:03.25")
        self.app.end.set("0:08")
        with tempfile.TemporaryDirectory() as directory:
            self.app.folder.set(directory)
            target = Path(directory).resolve() / "Test clip.mp4"

            def save(video, option, folder, start, end, precise, progress):
                self.assertEqual((video, option), (self.video, self.video.formats[0]))
                self.assertEqual((folder, start, end, precise), (target.parent, 3.25, 8.0, True))
                progress(0.75, "Writing clip…")
                target.touch()
                return target

            with patch("framecut.ui.save_video", side_effect=save) as save_video:
                self.app.save_button.invoke()
                self.assertTrue(self.app.busy)
                self.pump_until(lambda: not self.app.busy)
                save_video.assert_called_once()

            self.assertEqual(self.app.output, target, self.app.status.get())
            self.assertEqual(self.app.progress.get(), 1)
            self.assertEqual(self.app.status.get(), "Saved Test clip.mp4")
            self.assertTrue(target.is_file())

    def test_full_range_and_save_failure(self):
        self.load_video()
        self.app.clip_radio.invoke()
        with patch("framecut.ui.save_video") as save_video:
            self.app.save_button.invoke()
            save_video.assert_not_called()
        self.assertIn("shorter range", self.app.status.get())

        self.app.end.set("8")
        error_message = "Could not save the clip.\n" + " ".join(["Check the output folder permissions."] * 15)
        with patch("framecut.ui.save_video", side_effect=RuntimeError(error_message)):
            self.app.save_button.invoke()
            self.pump_until(lambda: not self.app.busy)
        self.assertIsNone(self.app.output)
        self.assertFalse(self.app.save_button.instate(["disabled"]))
        dialog = next(widget for widget in self.root.winfo_children() if isinstance(widget, tk.Toplevel))
        details = next(widget for widget in dialog.winfo_children() if isinstance(widget, tk.Text))
        self.assertEqual(details.get("1.0", "end-1c"), error_message)
        dialog.destroy()

    def test_close_waits_for_active_save(self):
        self.load_video()
        finish = threading.Event()

        def save(video, option, folder, start, end, precise, progress):
            if not finish.wait(4):
                raise TimeoutError("Test did not release the save operation.")
            return folder / "Saved.mkv"

        with patch("framecut.ui.save_video", side_effect=save):
            self.app.save_button.invoke()
            try:
                callback = self.root.protocol("WM_DELETE_WINDOW")
                self.root.tk.call(callback)
                self.assertTrue(self.app.busy)
                self.assertTrue(self.app.close_pending)
                self.assertFalse(self.destroyed)
            finally:
                finish.set()
            self.pump_until(lambda: self.destroyed)
