"""Exercise local video inspection and clipping without a network connection."""

import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from framecut.service import inspect_local, save_video


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "requires ffmpeg and ffprobe")
class LocalVideoTests(unittest.TestCase):
    def test_inspects_and_clips_local_video_without_downloading(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            source = folder / "Local sample.mp4"
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=160x90:r=30:d=3",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                "-vf", "drawbox=color=white:t=fill:enable='gte(t,1)'",
                "-map", "0:v", "-map", "1:a", "-shortest", "-c:v", "libx264", "-g", "90",
                "-c:a", "aac", str(source),
            ], check=True)
            original = source.read_bytes()
            progress = []

            with patch("framecut.service.retrieve") as retrieve:
                video = inspect_local(source)
                self.assertEqual(video.title, source.stem)
                self.assertAlmostEqual(video.duration, 3, delta=0.05)
                self.assertEqual(len(video.formats), 1)
                output = save_video(video, video.formats[0], folder, 1.25, 2.25, True,
                                    lambda fraction, _: progress.append(fraction))
                retrieve.assert_not_called()

            self.assertEqual(output.parent, folder)
            self.assertEqual(output.suffix, ".mp4")
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(progress[-1], 1)
            self.assertCountEqual(folder.iterdir(), [source, output])

            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                str(output),
            ], capture_output=True, check=True)
            metadata = json.loads(probe.stdout)
            self.assertAlmostEqual(float(metadata["format"]["duration"]), 1, delta=0.1)
            self.assertCountEqual(
                [stream["codec_type"] for stream in metadata["streams"]], ["video", "audio"],
            )

            # The source starts black and turns white before the requested cut.
            first_frame = subprocess.run([
                "ffmpeg", "-v", "error", "-i", str(output), "-frames:v", "1",
                "-pix_fmt", "gray", "-f", "rawvideo", "-",
            ], capture_output=True, check=True).stdout
            self.assertEqual(len(first_frame), 160 * 90)
            self.assertGreater(sum(first_frame) / len(first_frame), 230)

    def test_rejects_missing_and_non_media_paths(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            invalid = folder / "not a video.mp4"
            invalid.write_text("plain text", encoding="utf-8")
            for source in (folder / "missing.mp4", invalid):
                with self.subTest(source=source.name):
                    with self.assertRaises((ValueError, RuntimeError)):
                        inspect_local(source)

    def test_mp4_priming_bridge_copies_and_cleans_up(self):
        # Simulate the profile flag to exercise both real muxes on systems
        # without an HE-AAC encoder. No sample media is stored in the project.
        from framecut.export import _probe

        with TemporaryDirectory() as root:
            folder = Path(root)
            source = folder / "sample.mp4"
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=4",
                "-f", "lavfi", "-i", "anullsrc", "-shortest", "-c:v", "libx264",
                "-g", "30", "-c:a", "aac", str(source),
            ], check=True)
            video = inspect_local(source)

            def probe(program, path, *options):
                data = _probe(program, path, *options)
                if path == source.resolve():
                    data["streams"][1]["profile"] = "HE-AACv2"
                return data

            events = []
            with patch("framecut.export._probe", side_effect=probe):
                output = save_video(video, video.formats[0], folder, 1.4, 3, False,
                                    lambda f, msg: events.append(msg))
            self.assertIn("Remuxing clip", events)
            self.assertCountEqual(folder.iterdir(), [source, output])
            streams = _probe("ffprobe", output, "-show_streams")["streams"]
            self.assertEqual([s["codec_name"] for s in streams], ["h264", "aac"])
