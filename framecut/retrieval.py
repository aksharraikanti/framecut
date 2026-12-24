import logging
import re
from urllib.parse import urlsplit, parse_qs
from pathlib import Path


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


def extract(url, options=None, session=None):
    try:
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import DownloadError
    except ImportError:
        raise RuntimeError("YouTube support is missing. Open Diagnostics to check yt-dlp.") from None
    logger = logging.Logger("framecut.transfer")
    logger.addHandler(logging.NullHandler())
    config = dict(logger=logger, noplaylist=True, quiet=True, cachedir=False, socket_timeout=25,
                  js_runtimes={"node": {}}, abort_on_unavailable_fragment=True,
                  retries=3, fragment_retries=3, **(options or {}))
    try:
        if session is not None:
            url = normalize_url(url)
            config.update(session.options())
            config.update(extractor_retries=0, retries=0, fragment_retries=0)
        with YoutubeDL(config) as client:
            if session is not None and not client.cookiejar:
                raise ValueError("Empty isolated session")
            return client.extract_info(url, download=options is not None)
    except DownloadError as exc:
        message = _explain_download_error(str(exc), options is not None)
        if session is not None:
            message = message.replace("Browser sign-in does not carry over to Framecut.",
                                      "The isolated session did not satisfy this request.")
        raise RuntimeError(message) from None
    except Exception:
        if session is None:
            raise
        raise RuntimeError("The isolated session could not complete this request. "
                           "Disconnect and check access in Firefox. No anonymous retry was made.") from None


def _explain_download_error(error, downloading):
    # URLs can contain signed credentials and words that resemble error messages.
    # Use the remaining text only for classification and return fixed messages.
    detail = re.sub(r"(?:https?://|www\.)\S+", "", error.casefold())
    local_copy = "Use Open file with an authorized copy, such as your own YouTube Studio download."
    if re.search(r"\b(?:drm|digital rights management)\b", detail):
        return "YouTube reports that this video is DRM-protected. Framecut stopped.\n" + local_copy
    if re.search(r"\b(?:this video is private|private video|members.only|channel.s members)\b", detail):
        return "This YouTube video is private or restricted to members.\n" + local_copy
    if re.search(r"\b(?:sign|log)[ -]?in(?: is required| to confirm| to verify)\b|"
                 r"\b(?:please|must|need to) (?:sign|log) in\b|\bcaptcha\b", detail):
        return (
            "YouTube requires sign-in or verification for this request. Framecut stopped.\n"
            "Browser sign-in does not carry over to Framecut. " + local_copy
        )
    if re.search(r"\b(?:not (?:available|made .* available) in your country|"
                 r"not available (?:from|in) your location|geo.?restrict(?:ed|ion)|"
                 r"blocked in your country)\b", detail):
        return "YouTube reports that this video is unavailable in your location.\n" + local_copy
    if detail.strip() == "unavailable":
        return "Unavailable on YouTube. Check the link or open an authorized local copy."
    if re.search(r"\b(?:video (?:is )?unavailable|video (?:has been|was) (?:removed|deleted)|"
                 r"this video is no longer available|video does not exist)\b", detail):
        return "YouTube reports that this video is unavailable or was removed. Check the link.\n" + local_copy
    if re.search(r"\b(?:429|too many requests|rate[- ]limit(?:ed|ing)?)\b", detail):
        return "YouTube is limiting requests. Wait a while before refreshing formats or trying again."
    if re.search(r"\b(?:requested format is not available|no (?:video |downloadable )?formats? (?:found|available)|"
                 r"only images are available)\b", detail):
        return "YouTube did not offer the requested media format. Refresh formats and select an available option."
    if re.search(r"\b(?:timed? out|timeout|connection (?:reset|refused|aborted)|"
                 r"network (?:error|is unreachable)|unable to resolve|name resolution|"
                 r"name or service not known|temporary failure in name resolution|"
                 r"http error 5\d\d|certificate verify failed)\b", detail):
        return "Framecut could not connect to YouTube or its media server. Check your connection and try again."
    if re.search(r"\bhttp error 403\b", detail):
        return "The server refused the YouTube request (HTTP 403). Refresh formats and try again."
    operation = "download this video" if downloading else "load formats for this video"
    return f"Framecut could not {operation}. Check that the link opens on YouTube, then refresh formats."


def retrieve(url, selector, directory, progress, session=None):
    seen = {}
    count = selector.count("+") + 1

    def hook(event):
        total = event.get("total_bytes") or event.get("total_bytes_estimate")
        done = event.get("downloaded_bytes", 0)
        key = event.get("info_dict", {}).get("format_id")
        seen[key] = 1 if event["status"] == "finished" else min(done / total, 1) if total else 0
        progress(min(sum(seen.values()) / count, 1), f"Downloading stream {key} · {done / 1048576:.1f} MiB")

    extract(url, dict(format=selector, outtmpl="source.%(ext)s", paths={"home": str(directory)},
                      merge_output_format="mkv", progress_hooks=[hook], noprogress=True),
            **({"session": session} if session is not None else {}))
    files = list(Path(directory).glob("source.*"))
    if len(files) != 1 or files[0].suffix in (".part", ".ytdl") or not files[0].stat().st_size:
        raise RuntimeError("Download or merge incomplete. Refresh formats and retry.")
    return files[0]
