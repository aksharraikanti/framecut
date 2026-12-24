from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from yt_dlp.utils import DownloadError

from framecut.formats import Format
from framecut.service import Video, inspect_video, save_video


URL = "https://www.youtube.com/watch?v=AbCdEfG_123"
PROFILE = ("firefox", "/synthetic/only", None, "none")
INFO = {
    "title": "Sample",
    "duration": 4,
    "formats": [{"format_id": "18", "height": 360, "vcodec": "avc1", "acodec": "aac"}],
}


class SyntheticSession:
    def options(self):
        return {"cookiesfrombrowser": PROFILE}


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.youtube = self.enterContext(patch("yt_dlp.YoutubeDL"))
        self.extract = self.youtube.return_value.__enter__.return_value.extract_info
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def save(self, video, **kwargs):
        save_video(video, video.formats[0], self.folder, 0, 4, False, lambda *_: None, **kwargs)

    def test_session_is_explicit_for_each_operation(self):
        def fetch(url, *, download):
            if download:
                config = self.youtube.call_args.args[0]
                (Path(config["paths"]["home"]) / "source.mp4").write_bytes(b"sample")
            return INFO

        self.extract.side_effect = fetch
        session = SyntheticSession()
        with patch("framecut.service.export"):
            video = inspect_video(URL, session=session)
            self.save(video, session=session)
            video = inspect_video(URL)
            self.save(video)

        self.assertEqual(self.youtube.call_count, 4)
        for index, call in enumerate(self.youtube.call_args_list):
            config = call.args[0]
            self.assertNotIn("cookiefile", config)
            if index < 2:
                self.assertEqual(config["cookiesfrombrowser"], PROFILE)
            else:
                self.assertNotIn("cookiesfrombrowser", config)
        self.assertEqual([call.kwargs["download"] for call in self.extract.call_args_list],
                         [False, True, False, True])

    def test_challenge_stops_without_retry_or_exposing_details(self):
        video = Video(URL, "Sample", 4, [Format("18", "360p")])
        for session in (None, SyntheticSession()):
            for download in (False, True):
                with self.subTest(authenticated=session is not None, download=download):
                    self.youtube.reset_mock()
                    self.extract.side_effect = DownloadError(
                        "Sign in to confirm you’re not a bot. /synthetic/only "
                        "https://example.invalid/?token=private-value"
                    )
                    with self.assertRaisesRegex(RuntimeError, r"(?i)sign[ -]in") as caught:
                        if download:
                            self.save(video, session=session)
                        else:
                            inspect_video(URL, session=session)
                    self.youtube.assert_called_once()
                    self.extract.assert_called_once_with(URL, download=download)
                    self.assert_sanitized(caught.exception)
                    self.assertEqual(list(self.folder.iterdir()), [])

    def test_empty_cookie_jar_stops_before_request(self):
        self.youtube.return_value.__enter__.return_value.cookiejar = []
        with self.assertRaises(RuntimeError):
            inspect_video(URL, session=SyntheticSession())
        self.extract.assert_not_called()

    def test_browser_read_error_is_sanitized_without_anonymous_fallback(self):
        self.youtube.side_effect = OSError("Cannot read /synthetic/only: private-value")
        with self.assertRaises(RuntimeError) as caught:
            inspect_video(URL, session=SyntheticSession())
        self.youtube.assert_called_once()
        self.assert_sanitized(caught.exception)

    def assert_sanitized(self, error):
        for detail in ("/synthetic/only", "private-value", "https://"):
            self.assertNotIn(detail, str(error))
        self.assertTrue(error.__suppress_context__)
