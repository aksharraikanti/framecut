"""Exercise public video catalogs and staging without network access."""

from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from framecut import providers
from framecut.formats import Format
from framecut.service import Video


NASA_PAGE = "https://images.nasa.gov/details/Apollo%2011"
COMMONS_PAGE = "https://commons.wikimedia.org/wiki/File:Moon_walk.webm"
COMMONS_MEDIA = "https://upload.wikimedia.org/wikipedia/commons/1/12/Moon_walk.webm"


class ProviderTests(unittest.TestCase):
    def test_nasa_resolves_video_variants_in_quality_order(self):
        assets = "https://images-assets.nasa.gov"
        original = f"{assets}/video/Apollo%2011/Apollo%2011~orig.mov"
        small = f"{assets}/video/Apollo%2011/Apollo%2011~small.mp4"
        items = [
            {"href": small},
            {"href": f"{assets}/video/Apollo%2011/Apollo%2011~thumb.jpg"},
            {"href": "https://example.invalid/video/Apollo%2011~medium.mp4"},
            {"href": original},
        ]
        with patch.object(providers, "_metadata", return_value={"collection": {"items": items}}) as metadata:
            choices = providers.resolve(NASA_PAGE)

        metadata.assert_called_once_with("images-api.nasa.gov", "/asset/Apollo%2011")
        self.assertEqual(choices, [
            providers.Source("Apollo 11", "NASA · orig", original),
            providers.Source("Apollo 11", "NASA · small", small),
        ])

    def test_commons_queries_file_and_resolves_official_original(self):
        pages = [{"imageinfo": [
            {"url": "https://example.invalid/Moon_walk.webm"},
            {"url": COMMONS_MEDIA},
        ]}]
        with patch.object(providers, "_metadata", return_value={"query": {"pages": pages}}) as metadata:
            choices = providers.resolve(COMMONS_PAGE)

        metadata.assert_called_once()
        host, route = metadata.call_args.args
        self.assertEqual(host, "commons.wikimedia.org")
        endpoint = urlsplit(route)
        self.assertEqual(endpoint.path, "/w/api.php")
        query = parse_qs(endpoint.query)
        self.assertEqual(query["titles"], ["File:Moon_walk.webm"])
        self.assertEqual(query["prop"], ["imageinfo"])
        self.assertEqual(query["iiprop"], ["url"])
        self.assertEqual(choices, [providers.Source("Moon_walk", "Commons · original", COMMONS_MEDIA)])

    def test_rejects_invalid_links_before_catalog_lookup(self):
        links = (
            "http://images.nasa.gov/details/Apollo11",
            "https://user:password@commons.wikimedia.org/wiki/File:Moon_walk.webm",
            "https://127.0.0.1/Moon_walk.webm",
            "https://images.nasa.gov.example.invalid/details/Apollo11",
        )
        with patch.object(providers, "_metadata") as metadata:
            for link in links:
                with self.subTest(link=link), self.assertRaises(ValueError):
                    providers.resolve(link)
        metadata.assert_not_called()

    def test_extensionless_direct_link_requires_no_catalog_lookup(self):
        link = "https://media.example.com/download?id=123"
        with patch.object(providers, "_metadata") as metadata:
            choices = providers.resolve(link)
        metadata.assert_not_called()
        self.assertEqual(choices, [providers.Source("download", "Direct file", link)])

    def test_missing_catalog_media_has_clear_error(self):
        with patch.object(providers, "_metadata", return_value={}):
            for link in (NASA_PAGE, COMMONS_PAGE):
                with self.subTest(link=link), self.assertRaisesRegex(ValueError, "No supported public video"):
                    providers.resolve(link)

    def test_stage_keeps_download_available_until_cache_cleanup(self):
        source = providers.Source("Moon walk", "Commons · original", COMMONS_MEDIA)
        progress = Mock()

        def download(url, folder, callback):
            self.assertEqual(url, COMMONS_MEDIA)
            self.assertIs(callback, progress)
            path = folder / "download.webm"
            path.write_bytes(b"sample bytes")
            return path

        def inspect(path):
            self.assertEqual(path.read_bytes(), b"sample bytes")
            return Video("", path.stem, 3, [Format("local", "Original")], path)

        with patch.object(providers.direct, "download", side_effect=download) as fetch:
            with patch.object(providers, "inspect_local", side_effect=inspect) as inspect_local:
                video = providers.stage(source, progress)

        self.addCleanup(video.cache.cleanup)
        fetch.assert_called_once()
        inspect_local.assert_called_once_with(video.local_path)
        self.assertEqual(video.title, "Moon walk")
        self.assertTrue(video.local_path.is_file())
        video.cache.cleanup()
        self.assertFalse(video.local_path.parent.exists())

    def test_stage_removes_temporary_files_after_download_or_probe_failure(self):
        source = providers.Source("Moon walk", "Commons · original", COMMONS_MEDIA)

        for fail_download in (True, False):
            with self.subTest(fail_download=fail_download):
                staged_paths = []

                def download(url, folder, callback):
                    path = folder / "download.webm"
                    staged_paths.append(path)
                    path.write_bytes(b"incomplete file")
                    if fail_download:
                        raise RuntimeError("transfer failed")
                    return path

                with patch.object(providers.direct, "download", side_effect=download):
                    with patch.object(providers, "inspect_local", side_effect=ValueError("probe failed")) as probe:
                        expected = "transfer failed" if fail_download else "probe failed"
                        with self.assertRaisesRegex((RuntimeError, ValueError), expected):
                            providers.stage(source, Mock())

                self.assertEqual(probe.call_count, 0 if fail_download else 1)
                self.assertEqual(len(staged_paths), 1)
                self.assertFalse(staged_paths[0].parent.exists())
