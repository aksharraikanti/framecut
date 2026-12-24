"""Exercise export against synthetic video and a silent audio stream."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from framecut.clipping import clip_range
from framecut.export import ExportError, _probe, export


class ClipRangeTests(unittest.TestCase):
    def test_rejects_invalid_clip_times(self):
        for times in ((3, 2, 4), (-1, 2, 4), (1, 5, 4), (0, 2, float("nan"))):
            with self.subTest(times=times), self.assertRaises(ValueError):
                clip_range(*times)

    def test_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "clip.mkv"
            destination.write_bytes(b"existing")
            with self.assertRaisesRegex(ExportError, "already exists"):
                export(Path(directory) / "source.mp4", destination, 0, 4, 6, False, lambda *_: None)
            self.assertEqual(destination.read_bytes(), b"existing")


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not on PATH")
class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.source = Path(directory.name) / "source.mkv"
        captions = Path(directory.name) / "captions.srt"
        captions.write_text("1\n00:00:00,000 --> 00:00:05,500\nTest caption\n", encoding="utf-8")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x96:rate=24:duration=6",
             "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-i", str(captions), "-t", "6",
             "-c:v", "libx264", "-g", "48", "-keyint_min", "48", "-sc_threshold", "0",
             "-c:a", "aac", "-c:s", "srt", str(cls.source)],
            check=True,
        )

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.progress = []

    def _export(self, suffix, start, end, precise):
        destination = self.directory / f"clip{suffix}"
        self.assertEqual(
            export(self.source, destination, start, end, 6, precise,
                   lambda fraction, _: self.progress.append(fraction)),
            destination,
        )
        self.assertEqual(self.progress[0], 0)
        self.assertEqual(self.progress[-1], 1)
        self.assertEqual(self.progress, sorted(self.progress))
        return _probe("ffprobe", destination, "-show_streams", "-show_format")

    def _assert_streams(self, probe, duration, tolerance):
        self.assertEqual([(stream["codec_type"], stream["codec_name"]) for stream in probe["streams"]],
                         [("video", "h264"), ("audio", "aac")])
        self.assertAlmostEqual(float(probe["format"]["duration"]), duration, delta=tolerance)
        video, audio = probe["streams"]
        self.assertAlmostEqual(float(video["start_time"]), float(audio["start_time"]), delta=0.15)

    def test_whole_export_copies_streams_without_captions(self):
        self._assert_streams(self._export(".mkv", 0, 6, True), 6, 0.15)

    def test_fast_export_starts_at_previous_keyframe(self):
        self._assert_streams(self._export(".mkv", 3.3, 5.4, False), 3.4, 0.3)

    def test_precise_export_has_requested_duration(self):
        self._assert_streams(self._export(".mp4", 1.3, 3.1, True), 1.8, 0.1)

    def test_missing_audio_is_rejected(self):
        source = self.directory / "silent-video-only.mkv"
        destination = self.directory / "clip.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.source), "-map", "0:v:0",
                        "-c", "copy", str(source)], check=True)
        with self.assertRaisesRegex(ExportError, "no audio"):
            export(source, destination, 0, 6, 6, False, lambda *_: None)
        self.assertFalse(destination.exists())

    def test_new_destination_is_not_overwritten_during_publish(self):
        destination = self.directory / "clip.mkv"

        def competing_write(*_):
            destination.write_bytes(b"existing")

        with patch("framecut.export._verify", side_effect=competing_write):
            with self.assertRaisesRegex(ExportError, "already exists"):
                export(self.source, destination, 0, 6, 6, False, lambda *_: None)
        self.assertEqual(destination.read_bytes(), b"existing")
        self.assertEqual(list(self.directory.iterdir()), [destination])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not on PATH")
class WebMExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        encoders = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], text=True)
        if "libvpx-vp9" not in encoders or "libopus" not in encoders:
            raise unittest.SkipTest("The FFmpeg build lacks VP9 or Opus encoding")
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.directory = Path(directory.name)
        cls.source = cls.directory / "source.webm"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x96:rate=24:duration=8",
             "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "8",
             "-c:v", "libvpx-vp9", "-g", "48", "-c:a", "libopus", str(cls.source)],
            check=True,
        )

    def test_fast_export_copies_vp9_and_opus(self):
        destination = self.directory / "fast.mkv"
        export(self.source, destination, 3.75, 6.25, 8, False, lambda *_: None)
        result = _probe("ffprobe", destination, "-show_streams", "-show_format")
        self.assertEqual([stream["codec_name"] for stream in result["streams"]], ["vp9", "opus"])
        self.assertAlmostEqual(float(result["format"]["duration"]), 4.25, delta=0.15)
        video, audio = result["streams"]
        self.assertAlmostEqual(float(video["start_time"]), float(audio["start_time"]), delta=0.1)

    def test_precise_export_encodes_short_vp9_tail(self):
        destination = self.directory / "precise.mp4"
        export(self.source, destination, 7.7, 8, 8, True, lambda *_: None)
        result = _probe("ffprobe", destination, "-show_streams", "-show_format")
        self.assertEqual([stream["codec_name"] for stream in result["streams"]], ["h264", "aac"])
        self.assertAlmostEqual(float(result["format"]["duration"]), 0.3, delta=0.08)

    def test_near_tail_truncation_does_not_publish_a_whole_export(self):
        damaged = self.directory / "truncated.webm"
        damaged.write_bytes(self.source.read_bytes()[:-3000])
        destination = self.directory / "truncated.mkv"
        with self.assertRaises(ExportError):
            export(damaged, destination, 0, 8, 8, False, lambda *_: None)
        self.assertFalse(destination.exists())
