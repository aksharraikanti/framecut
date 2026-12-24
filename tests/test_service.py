from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from yt_dlp import YoutubeDL

from framecut.formats import Format, select_formats
from framecut.retrieval import normalize_url, retrieve
from framecut.service import Video, parse_time, save_video


class TimestampTests(unittest.TestCase):
    def test_seconds_and_colon_notation(self):
        for raw, expected in (
            ("0", 0),
            (" 75.125 ", 75.125),
            ("01:02.5", 62.5),
            ("01:02:03.25", 3723.25),
        ):
            with self.subTest(raw=raw):
                self.assertAlmostEqual(parse_time(raw), expected)

    def test_invalid_timestamps(self):
        for raw in ("", "nan", "Inf", "-1", "1:60", "1:00:60", "1:60:00", "1::2", "1:2:3:4"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    parse_time(raw)


class YouTubeURLTests(unittest.TestCase):
    video_id = "AbCdEfG_123"
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"

    def test_normalizes_video_urls_and_drops_extra_parameters(self):
        for url in (
            f" https://www.youtube.com/watch?v={self.video_id}&list=PL123&t=15 ",
            f"https://m.youtube.com/watch?v={self.video_id}",
            f"https://youtu.be/{self.video_id}?si=example",
            f"https://www.youtube.com/shorts/{self.video_id}",
            f"https://www.youtube.com/embed/{self.video_id}",
        ):
            with self.subTest(url=url):
                self.assertEqual(normalize_url(url), self.canonical_url)

    def test_rejects_non_video_and_other_hosts(self):
        for url in (
            "https://www.youtube.com/playlist?list=PL123",
            "https://www.youtube.com/watch?v=too-short",
            f"https://www.youtube.com.example.org/watch?v={self.video_id}",
            f"https://www.youtube.com@example.org/watch?v={self.video_id}",
            f"file://www.youtube.com/watch?v={self.video_id}",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    normalize_url(url)


class FormatSelectionTests(unittest.TestCase):
    def test_resolution_then_frame_rate_with_audio(self):
        formats = [
            {"format_id": "sb0", "vcodec": "none", "acodec": "none", "height": 2160},
            {"format_id": "drm-2160", "vcodec": "avc1", "acodec": "none", "height": 2160,
             "width": 3840, "fps": 30, "ext": "mp4", "has_drm": True},
            {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128, "ext": "m4a"},
            {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080, "width": 1920,
             "fps": 30, "ext": "mp4"},
            {"format_id": "298", "vcodec": "avc1", "acodec": "none", "height": 720, "width": 1280,
             "fps": 120, "ext": "mp4"},
            {"format_id": "299", "vcodec": "avc1", "acodec": "none", "height": 1080, "width": 1920,
             "fps": 60, "ext": "mp4"},
            {"format_id": "18", "vcodec": "avc1", "acodec": "mp4a.40.2", "height": 360, "width": 640,
             "fps": 30, "ext": "mp4"},
        ]

        choices = select_formats({"formats": formats})
        selectors = [choice.selector for choice in choices]

        self.assertEqual(selectors[0], "299+140")
        self.assertIn("1080", choices[0].label)
        self.assertIn("298+140", selectors)
        self.assertIn("18", selectors)
        self.assertNotIn("140", selectors)
        self.assertNotIn("sb0", selectors)
        self.assertNotIn("drm-2160+140", selectors)

    def test_falls_back_to_muxed_format_when_video_only_cannot_be_paired(self):
        formats = [
            {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080, "width": 1920,
             "fps": 30, "ext": "mp4"},
            {"format_id": "18", "vcodec": "avc1", "acodec": "mp4a.40.2", "height": 360, "width": 640,
             "fps": 30, "ext": "mp4"},
        ]

        self.assertEqual([choice.selector for choice in select_formats({"formats": formats})], ["18"])

    def test_rejects_video_only_when_no_audio_is_available(self):
        formats = [
            {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080, "width": 1920,
             "fps": 30, "ext": "mp4"},
        ]
        with self.assertRaises(ValueError):
            select_formats({"formats": formats})


class RetrievalTests(unittest.TestCase):
    def test_download_destination_treats_percent_template_syntax_as_literal(self):
        with TemporaryDirectory() as root:
            directory = Path(root) / "User's %(title)s files"
            directory.mkdir()

            def write_local_result(url, options):
                with YoutubeDL(options) as client:
                    filename = client.prepare_filename({"title": "Changed", "ext": "mp4"})
                Path(filename).write_bytes(b"placeholder")

            with patch("framecut.retrieval.extract", side_effect=write_local_result):
                source = retrieve(YouTubeURLTests.canonical_url, "18", directory, lambda *_: None)

            self.assertEqual(source, directory / "source.mp4")

    def test_save_cleans_partial_download_and_preserves_existing_file(self):
        choice = Format("18", "360p")
        video = Video(YouTubeURLTests.canonical_url, "Test", 4.0, [choice])
        with TemporaryDirectory() as root:
            directory = Path(root)
            existing = directory / "Test.mkv"
            existing.write_bytes(b"keep me")

            def fail_after_writing(url, selector, staging, progress):
                (staging / "source.mp4.part").write_bytes(b"incomplete")
                raise RuntimeError("Download interrupted")

            with patch("framecut.service.retrieve", side_effect=fail_after_writing):
                with self.assertRaisesRegex(RuntimeError, "Download interrupted"):
                    save_video(video, choice, directory, 0, 4, False, lambda *_: None)

            self.assertEqual(list(directory.iterdir()), [existing])
            self.assertEqual(existing.read_bytes(), b"keep me")


if __name__ == "__main__":
    unittest.main()
