"""Download an anonymous, public HTTPS video file into a staging directory."""

import http.client
import ipaddress
import shutil
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

MAX_REDIRECTS = 5
IO_TIMEOUT = 20
CHUNK_BYTES = 256 * 1024
PROGRESS_INTERVAL = 0.1
USER_AGENT = "Framecut (desktop video clip editor)"

_MEDIA_TYPES = {
    "application/mp4": ".mp4",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "application/x-matroska": ".mkv",
    "video/matroska": ".mkv",
    "video/x-matroska": ".mkv",
}
_EXTENSIONS = set(_MEDIA_TYPES.values())
_REDIRECTS = {301, 302, 303, 307, 308}
_GENERIC_TYPES = {"", "application/octet-stream", "binary/octet-stream"}


def _is_public(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        if ip.ipv4_mapped:
            return _is_public(ip.ipv4_mapped)
        if ip.sixtofour or ip.teredo:
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved)


def validate_url(url: str) -> str:
    url = url.strip()
    if not url or any(ord(char) < 33 or ord(char) == 127 for char in url) or "\\" in url:
        raise ValueError("Enter a direct HTTPS video URL.")
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        raise ValueError("Enter a valid HTTPS video URL.") from None
    if parts.scheme != "https" or not host:
        raise ValueError("Enter a direct HTTPS video URL.")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Remove credentials from the video URL.")
    if "%" in host or port == 0:
        raise ValueError("Enter a valid public HTTPS host.")
    host = host.rstrip(".")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise ValueError("Enter a valid public HTTPS host.") from None
        labels = host.lower().split(".")
        if (
            len(labels) < 2
            or labels[-1] in {"localhost", "local", "internal", "invalid", "test", "example"}
            or any(
                not label
                or label.startswith("-")
                or label.endswith("-")
                or any(not (char.isalnum() or char == "-") for char in label)
                for label in labels
            )
        ):
            raise ValueError("Enter a valid public HTTPS host.")
    else:
        if not _is_public(literal):
            raise ValueError("The video URL must use a public host.")
        if literal.version == 6:
            host = f"[{host}]"
    authority = host if port in (None, 443) else f"{host}:{port}"
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/%?:@!$&'()*+,;=-._~")
    return urlunsplit(("https", authority, path, query, ""))


def _connect(host, port):
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(not _is_public(entry[4][0]) for entry in addresses):
        raise ValueError("The video URL must resolve to public addresses.")

    connection = http.client.HTTPSConnection(host, port, timeout=IO_TIMEOUT)

    def connect_to_address(_, timeout, source_address):
        # Connect to the addresses just validated. HTTPS still verifies the URL hostname.
        for family, socktype, protocol, _, address in addresses:
            sock = socket.socket(family, socktype, protocol)
            try:
                sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(address)
            except OSError as error:
                last_error = error
                sock.close()
            else:
                return sock
        raise last_error

    connection._create_connection = connect_to_address
    return connection


def _media_extension(response, path):
    content_type = (response.getheader("Content-Type") or "").partition(";")[0].strip().lower()
    if content_type not in _MEDIA_TYPES and content_type not in _GENERIC_TYPES:
        raise RuntimeError("The link did not return a supported MP4, WebM, MOV, or MKV file.")
    encoding = (response.getheader("Content-Encoding") or "identity").strip().lower()
    if encoding != "identity":
        raise RuntimeError("The server returned an encoded video response.")
    if Path(unquote(path)).suffix.lower() in {".m3u", ".m3u8", ".mpd"}:
        raise RuntimeError("Playlist links are unsupported. Enter a direct video file URL.")
    return _MEDIA_TYPES.get(content_type), Path(unquote(path)).suffix.lower()


def _content_length(response):
    length = response.getheader("Content-Length")
    if length is None:
        return None
    if not length.isascii() or not length.isdecimal() or len(length) > 20:
        raise RuntimeError("The server returned an invalid video size.")
    return int(length)


def _identify_extension(header, mime_extension, path_extension):
    if len(header) >= 12 and header[4:8] in {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}:
        compatible = {".mp4", ".mov"}
        default = ".mov" if header[8:12] == b"qt  " else ".mp4"
    elif header.startswith(b"\x1a\x45\xdf\xa3"):
        compatible = {".webm", ".mkv"}
        default = ".mkv"
    else:
        raise RuntimeError("The response does not look like an MP4, WebM, MOV, or MKV file.")
    if mime_extension and mime_extension not in compatible:
        raise RuntimeError("The video content does not match the server's declared file type.")
    if mime_extension:
        return mime_extension
    if path_extension in _EXTENSIONS and path_extension in compatible:
        return path_extension
    return default


def _save(response, path, directory, progress):
    mime_extension, path_extension = _media_extension(response, path)
    size = _content_length(response)
    available = shutil.disk_usage(directory).free
    if size is not None and size > available:
        raise RuntimeError("There is not enough free disk space to download the video.")
    header = response.read(12)
    extension = _identify_extension(header, mime_extension, path_extension)
    destination = directory / f"source{extension}"
    received = 0
    last_update = 0.0
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".source-", suffix=".part", delete=False) as file:
            temporary = Path(file.name)
            block = header
            while block:
                received += len(block)
                if received > available:
                    raise RuntimeError("There is not enough free disk space to download the video.")
                file.write(block)
                now = time.monotonic()
                if now - last_update >= PROGRESS_INTERVAL:
                    fraction = min(received / size, 0.99) if size else 0
                    progress(fraction, f"Downloading video ({received / 1024**2:.1f} MiB)")
                    last_update = now
                block = response.read1(CHUNK_BYTES)
        if size is not None and received != size:
            raise RuntimeError("The video download ended before the advertised size.")
        temporary.rename(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination


def download(url: str, directory: Path, progress) -> Path:
    url = validate_url(url)
    progress(0, "Connecting to video host")
    try:
        for redirect_count in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            connection = _connect(parts.hostname, parts.port or 443)
            target = parts.path + (f"?{parts.query}" if parts.query else "")
            try:
                connection.request("GET", target, headers={"Accept-Encoding": "identity", "User-Agent": USER_AGENT})
                with connection.getresponse() as response:
                    if response.status in _REDIRECTS:
                        location = response.getheader("Location")
                        if redirect_count == MAX_REDIRECTS or not location:
                            raise RuntimeError("The video server returned too many redirects or an incomplete redirect.")
                        url = validate_url(urljoin(url, location))
                        continue
                    if response.status != 200:
                        raise RuntimeError(f"The video server returned HTTP {response.status}.")
                    destination = _save(response, parts.path, directory, progress)
            finally:
                connection.close()
            progress(1, "Video downloaded")
            return destination
    except (OSError, http.client.HTTPException) as error:
        raise RuntimeError("Could not download the video. Check the link and your connection.") from error
