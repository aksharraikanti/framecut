"""Exercise real yt-dlp transfer and merging without relying on a public URL."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from framecut.service import inspect_video, save_video
from framecut.export import _probe


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("FRAMECUT_LOOPBACK") == "1", "requires local HTTP listener")
class Transfer(unittest.TestCase):
    def test_split_streams(self):
        with tempfile.TemporaryDirectory(prefix="fixture-%(title)s-") as root:
            folder = Path(root)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=s=320x180:r=60:d=4", "-f", "lavfi", "-i",
                            "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-c:v", "libx264",
                            "-g", "60", str(folder / "v.mp4"), "-map", "1:a", "-t", "4",
                            "-c:a", "aac", str(folder / "a.m4a")], check=True)
            server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=root))
            self.addCleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            base = f"http://127.0.0.1:{server.server_port}/"

            def local(client, url, download=True, **kwargs):
                return client.process_ie_result(dict(id="AbCdEfG_123", title="Test",
                    duration=4, extractor="fixture", extractor_key="Fixture", webpage_url=url,
                    formats=[
                        dict(format_id="a", url=base+"a.m4a", vcodec="none", acodec="aac"),
                        dict(format_id="v", url=base+"v.mp4", vcodec="avc1", acodec="none",
                             height=180, width=320, fps=60)]), download=download)

            with patch.object(YoutubeDL, "extract_info", local):
                video = inspect_video("https://youtu.be/AbCdEfG_123")
                progress = []
                for start, end, precise in [(0, 4, False), (1.4, 3.3, False), (1.4, 3.3, True)]:
                    output = save_video(video, video.formats[0], folder, start, end, precise,
                                        lambda f, msg: progress.append(f))
                    streams = _probe("ffprobe", output, "-show_streams")["streams"]
                    self.assertEqual([s["codec_type"] for s in streams], ["video", "audio"])
                    self.assertEqual(streams[0]["height"], 180)
                    self.assertEqual(streams[0]["r_frame_rate"], "60/1")
                    self.assertEqual(progress[-1], 1)
                    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(output),
                                    "-f", "null", "-"], check=True)
                (folder / "a.m4a").unlink()
                with self.assertRaises(RuntimeError):
                    save_video(video, video.formats[0], folder, 0, 4, False, lambda *_: None)
                self.assertFalse(list(folder.glob(".framecut-*")))
                self.assertFalse((folder / "Test (1).mkv").exists())


class Failure(unittest.TestCase):
    def test_error_propagates(self):
        with patch.object(YoutubeDL, "extract_info", side_effect=DownloadError("Unavailable")):
            with self.assertRaisesRegex(RuntimeError, "Unavailable"):
                inspect_video("https://youtu.be/AbCdEfG_123")
