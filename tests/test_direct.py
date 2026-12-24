import io
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from framecut.direct import USER_AGENT, _connect, download, validate_url

URL = "https://cdn.example.com/video.mp4"
MP4 = b"\x00\x00\x00\x14ftypisom" + b"media data"


class Response(io.BytesIO):
    def __init__(self, body=b"", status=200, **headers):
        super().__init__(body)
        self.status = status
        self.headers = {name.replace("_", "-").lower(): value for name, value in headers.items()}

    def getheader(self, name):
        return self.headers.get(name.lower())


class DirectDownloadTests(unittest.TestCase):
    def setUp(self):
        staging = tempfile.TemporaryDirectory()
        self.addCleanup(staging.cleanup)
        self.directory = Path(staging.name)
        self.progress = Mock()

    def test_public_https_url_normalization(self):
        self.assertEqual(validate_url(" HTTPS://EXAMPLE.COM:443/video.mp4?q=a%20b#t=0 "),
                         "https://example.com/video.mp4?q=a%20b")

    def test_rejects_unsafe_urls(self):
        for url in (
            "http://example.com/file.mp4",
            "https://person:secret@example.com/file.mp4",
            "https://localhost/file.mp4",
            "https://127.0.0.1/file.mp4",
            "https://[::ffff:127.0.0.1]/file.mp4",
            "https://100.64.0.2/file.mp4",
            "https://224.0.0.1/file.mp4",
            "https://example.com/\r\nHost: localhost",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_url(url)

    def test_rejects_dns_with_private_address(self):
        with patch("framecut.direct.socket.getaddrinfo", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
        ]), self.assertRaisesRegex(ValueError, "public addresses"):
            _connect("cdn.example.com", 443)

    def test_pins_connection_to_validated_dns_address(self):
        address = ("1.1.1.1", 443)
        with patch("framecut.direct.socket.getaddrinfo", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", address),
        ]) as resolver, patch("framecut.direct.socket.socket") as socket_factory:
            connection = _connect("cdn.example.com", 443)
            self.assertEqual(connection.host, "cdn.example.com")
            self.assertIs(connection._create_connection(("cdn.example.com", 443), 10, None),
                          socket_factory.return_value)
            resolver.assert_called_once_with("cdn.example.com", 443, type=socket.SOCK_STREAM)
            socket_factory.return_value.connect.assert_called_once_with(address)

    def test_follows_public_redirect_and_writes_video(self):
        first = Mock()
        first.getresponse.return_value = Response(status=302, Location="https://media.example.org/media?asset=1")
        second = Mock()
        second.getresponse.return_value = Response(MP4, Content_Type="video/mp4", Content_Length=str(len(MP4)))
        with patch("framecut.direct._connect", side_effect=[first, second]) as connect:
            source = download(URL, self.directory, self.progress)
        self.assertEqual(source.suffix, ".mp4")
        self.assertEqual(source.read_bytes(), MP4)
        self.assertEqual(list(self.directory.iterdir()), [source])
        self.assertEqual([call.args for call in connect.call_args_list],
                         [("cdn.example.com", 443), ("media.example.org", 443)])
        second.request.assert_called_once_with(
            "GET", "/media?asset=1", headers={"Accept-Encoding": "identity", "User-Agent": USER_AGENT}
        )
        self.assertEqual(self.progress.call_args.args[0], 1)

    def test_redirect_cannot_address_private_or_credential_url(self):
        for location in ("https://169.254.169.254/file.mp4", "https://u:p@media.example.org/file.mp4"):
            with self.subTest(location=location):
                connection = Mock()
                connection.getresponse.return_value = Response(status=302, Location=location)
                with patch("framecut.direct._connect", return_value=connection) as connect:
                    with self.assertRaises(ValueError):
                        download(URL, self.directory, self.progress)
                connect.assert_called_once()

    def test_rejects_html_even_when_mislabeled(self):
        connection = Mock()
        connection.getresponse.return_value = Response(b"<html>Unauthorized</html>", Content_Type="video/mp4")
        with patch("framecut.direct._connect", return_value=connection):
            with self.assertRaisesRegex(RuntimeError, "does not look like"):
                download(URL, self.directory, self.progress)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_cleans_partial_on_truncation_or_insufficient_space(self):
        options = [
            (Response(MP4, Content_Length=str(len(MP4) + 5)), 1000, "ended before"),
            (Response(MP4), 15, "free disk space"),
            (Response(MP4, Content_Length=str(len(MP4))), 15, "free disk space"),
        ]
        for response, limit, message in options:
            with self.subTest(limit=limit):
                connection = Mock()
                connection.getresponse.return_value = response
                with patch("framecut.direct._connect", return_value=connection), patch("framecut.direct.shutil.disk_usage", return_value=Mock(free=limit)):
                    with self.assertRaisesRegex(RuntimeError, message):
                        download(URL, self.directory, self.progress)
                self.assertEqual(list(self.directory.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
