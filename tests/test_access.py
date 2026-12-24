from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from framecut.formats import Format
from framecut.service import Video, inspect_video, save_video


YOUTUBE_URL = "https://www.youtube.com/watch?v=AbCdEfG_123"
ACCESS_ERROR = (
    "ERROR: [youtube] AbCdEfG_123: Sign in to confirm you’re not a bot. "
    "Use --cookies-from-browser or --cookies for the authentication. "
    "See https://github.com/yt-dlp/yt-dlp/wiki/FAQ for details."
)


class YouTubeAccessTests(unittest.TestCase):
    def assert_friendly_access_error(self, error):
        message = str(error)
        self.assertIn("YouTube", message)
        self.assertRegex(message.lower(), r"sign[ -]in")
        for raw_detail in ("ERROR:", "[youtube]", "AbCdEfG_123", "--cookies", "https://"):
            self.assertNotIn(raw_detail, message)

    def test_inspect_explains_youtube_sign_in_requirement(self):
        with patch.object(YoutubeDL, "extract_info", side_effect=DownloadError(ACCESS_ERROR)) as extract:
            with self.assertRaises(RuntimeError) as caught:
                inspect_video(YOUTUBE_URL)

        extract.assert_called_once_with(YOUTUBE_URL, download=False)
        self.assert_friendly_access_error(caught.exception)

    def test_inspect_classifies_errors_without_exposing_raw_details(self):
        cases = (
            ("This video is private. Sign in if you have access.", "private"),
            ("The uploader has not made this video available in your country.", "unavailable in your location"),
            ("Video unavailable. This video has been removed by the uploader.", "unavailable or was removed"),
            ("HTTP Error 429: Too Many Requests", "limiting requests"),
            ("Unable to download webpage: The read operation timed out", "could not connect"),
            ("Requested format is not available. Use --list-formats", "requested media format"),
            ("This video is DRM protected", "DRM-protected"),
            ("HTTP Error 403: Forbidden", "HTTP 403"),
            ("Unexpected extractor error", "could not load formats"),
        )
        sensitive_url = "https://example.invalid/video?token=secret&hint=drm"
        for detail, expected in cases:
            with self.subTest(detail=detail):
                error = DownloadError(f"ERROR: [youtube] AbCdEfG_123: {detail} {sensitive_url}")
                with patch.object(YoutubeDL, "extract_info", side_effect=error):
                    with self.assertRaisesRegex(RuntimeError, expected) as caught:
                        inspect_video(YOUTUBE_URL)
                for raw_detail in ("https://", "secret", "AbCdEfG_123", "ERROR:"):
                    self.assertNotIn(raw_detail, str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)

    def test_save_explains_youtube_sign_in_requirement_and_removes_staged_file(self):
        choice = Format("18", "360p")
        video = Video(YOUTUBE_URL, "Test video", 4, [choice])

        def fail_during_download(client, url, *, download):
            self.assertEqual(url, YOUTUBE_URL)
            self.assertTrue(download)
            staging = Path(client.params["paths"]["home"])
            (staging / "source.mp4.part").write_bytes(b"partial")
            raise DownloadError(ACCESS_ERROR)

        with TemporaryDirectory() as root:
            folder = Path(root)
            with patch.object(YoutubeDL, "extract_info", autospec=True, side_effect=fail_during_download) as extract:
                with self.assertRaises(RuntimeError) as caught:
                    save_video(video, choice, folder, 0, video.duration, False, lambda *_: None)

            extract.assert_called_once()
            self.assert_friendly_access_error(caught.exception)
            self.assertEqual(list(folder.iterdir()), [])
