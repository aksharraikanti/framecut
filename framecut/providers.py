"""Resolve official public catalogs. Media is staged once for repeated local edits."""
from dataclasses import dataclass, replace
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote, urlencode, urlsplit

from . import direct
from .service import inspect_local


@dataclass(frozen=True)
class Source:
    title: str
    version: str
    url: str


def _metadata(host, route):
    connection = HTTPSConnection(host, timeout=20)
    try:
        connection.request("GET", route, headers={
            "User-Agent": "Framecut/1.0 (https://github.com/aksharraikanti/framecut)",
            "Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{host} returned HTTP {response.status}. Check the public file page.")
        return json.loads(response.read(2_000_000))
    except (OSError, HTTPException, ValueError) as exc:
        raise RuntimeError(f"Could not read {host}. Check your connection and try later.") from exc
    finally:
        connection.close()


def _nasa(key):
    data = _metadata("images-api.nasa.gov", "/asset/" + quote(key, safe=""))
    variants = {}
    for item in data.get("collection", {}).get("items", []):
        part = urlsplit(item.get("href", ""))
        if part.hostname != "images-assets.nasa.gov" or not part.path.startswith("/video/"):
            continue
        path = unquote(part.path)
        if not path.lower().endswith((".mp4", ".mov", ".webm", ".mkv")):
            continue
        version = Path(path).stem.rsplit("~", 1)[-1].lower()
        url = "https://images-assets.nasa.gov" + quote(path, safe="/")
        variants[version] = Source(key, "NASA · " + version, url)
    return [variants[k] for k in ("orig", "large", "medium", "small", "mobile", "preview")
            if k in variants]


def _commons(title):
    query = urlencode(dict(action="query", format="json", formatversion=2,
                           prop="imageinfo", iiprop="url", titles=title))
    data = _metadata("commons.wikimedia.org", "/w/api.php?" + query)
    for page in data.get("query", {}).get("pages", []):
        for info in page.get("imageinfo", []):
            url = info.get("url", "")
            if urlsplit(url).hostname == "upload.wikimedia.org":
                return [Source(Path(title[5:]).stem, "Commons · original", direct.validate_url(url))]
    return []


def resolve(link):
    parts = urlsplit(link)
    if parts.scheme != "https" or parts.username is not None or parts.password is not None:
        raise ValueError("Use a public HTTPS media link without login details.")
    path = unquote(parts.path).rstrip("/")
    if parts.netloc.lower() == "images.nasa.gov" and path.startswith("/details/"):
        choices = _nasa(path[9:])
    elif parts.netloc.lower() == "commons.wikimedia.org" and path.startswith("/wiki/File:"):
        choices = _commons(path[6:])
    else:
        choices = [Source(Path(path).stem or "Video", "Direct file", direct.validate_url(link))]
    if not choices:
        raise ValueError("No supported public video found. Choose a downloadable MP4, MOV, WebM or MKV.")
    return choices


def stage(source, progress):
    cache = TemporaryDirectory(prefix="framecut-")
    try:
        path = direct.download(source.url, Path(cache.name), progress)
        video = inspect_local(path)
        return replace(video, title=source.title, cache=cache)
    except BaseException:
        cache.cleanup()
        raise
