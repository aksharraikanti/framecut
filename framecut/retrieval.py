import logging
import re
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError


def normalize_url(url):
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or any(c.isspace() for c in url):
        raise ValueError("Paste a complete YouTube URL including https://")
    host = parts.netloc.lower()
    key = ""
    if host == "youtu.be":
        key = parts.path[1:]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if parts.path == "/watch":
            ids = parse_qs(parts.query).get("v", [])
            if len(ids) == 1:
                key = ids[0]
        elif parts.path.startswith(("/shorts/", "/embed/", "/live/")):
            key = parts.path.split("/", 2)[2]
    if not re.fullmatch("[A-Za-z0-9_-]{11}", key):
        raise ValueError("Use a single YouTube watch, Shorts or youtu.be video link.")
    return "https://www.youtube.com/watch?v=" + key


def extract(url, options=None):
    logger = logging.Logger("framecut.transfer")
    logger.addHandler(logging.NullHandler())
    config = dict(logger=logger, noplaylist=True, quiet=True, cachedir=False, socket_timeout=25,
                  js_runtimes={"node": {}}, abort_on_unavailable_fragment=True,
                  retries=3, fragment_retries=3, **(options or {}))
    try:
        with YoutubeDL(config) as client:
            return client.extract_info(url, download=options is not None)
    except DownloadError as exc:
        detail = str(exc).casefold()
        sign_in_required = re.search(
            r"\b(?:(?:please|must|need to) (?:sign|log) in|"
            r"(?:sign|log)[ -]?in (?:is required|to confirm))\b",
            detail,
        )
        if sign_in_required or "captcha challenge before playback" in detail:
            raise RuntimeError(
                "YouTube requires sign-in or verification for this request. Framecut stopped.\n"
                "Browser sign-in does not carry over to Framecut. Use Open file with an authorized copy, such as your own YouTube Studio download."
            ) from exc
        raise RuntimeError(f"{exc}\nCheck your connection and public access. Refresh formats or update yt-dlp.") from exc


def retrieve(url, selector, directory, progress):
    seen = {}
    count = selector.count("+") + 1

    def hook(event):
        total = event.get("total_bytes") or event.get("total_bytes_estimate")
        done = event.get("downloaded_bytes", 0)
        key = event.get("info_dict", {}).get("format_id")
        seen[key] = 1 if event["status"] == "finished" else min(done / total, 1) if total else 0
        progress(min(sum(seen.values()) / count, 1), f"Downloading stream {key} · {done / 1048576:.1f} MiB")

    extract(url, dict(format=selector, outtmpl="source.%(ext)s", paths={"home": str(directory)},
                      merge_output_format="mkv", progress_hooks=[hook], noprogress=True))
    files = list(Path(directory).glob("source.*"))
    if len(files) != 1 or files[0].suffix in (".part", ".ytdl") or not files[0].stat().st_size:
        raise RuntimeError("Download or merge incomplete. Refresh formats and retry.")
    return files[0]
