"""Inspect Framecut's runtime without starting the GUI or contacting a service."""

from importlib import metadata
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, build_opener


_REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"
_NODE_MINIMUM = (22, 18, 0)
_PYPI_PROJECT = "https://pypi.org/pypi/yt-dlp/json"
_PYPI_RESPONSE_LIMIT = 4 * 1024 * 1024


def _installed(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _version_numbers(version: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version.strip())
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def _pins() -> dict[str, str]:
    try:
        requirements = _REQUIREMENTS.read_text(encoding="utf-8")
    except OSError:
        return {}
    return dict(re.findall(r"^([\w-]+)==([^\s#]+)", requirements, flags=re.MULTILINE))


def _package_status(name: str, pinned: str | None) -> str:
    installed = _installed(name)
    restore = "Run .venv/bin/python -m pip install -r requirements.txt."
    if installed is None:
        return f"{name}: missing. {restore}"
    if pinned is None:
        return f"{name}: {installed} (could not read the pin in requirements.txt)"
    if installed == pinned:
        return f"{name}: {installed} (pinned)"
    installed_numbers = _version_numbers(installed)
    pinned_numbers = _version_numbers(pinned)
    if installed_numbers and pinned_numbers and installed_numbers < pinned_numbers:
        return f"{name}: {installed} is older than the pinned {pinned}. {restore}"
    return f"{name}: {installed} differs from the pinned {pinned}. Restore the tested pair if extraction fails. {restore}"


def _command(*args: str) -> tuple[str, str | None]:
    executable = shutil.which(args[0])
    if executable is None:
        return "", "not found on PATH"
    try:
        result = subprocess.run(
            [executable, *args[1:]],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "", "version or capability check timed out"
    except OSError:
        return "", "could not be started"
    if result.returncode:
        return "", f"check exited with status {result.returncode}"
    return result.stdout, None


def _node_status() -> str:
    output, error = _command("node", "--version")
    fix = "Use Node.js 22.18.0 or newer on PATH."
    if error:
        return f"Node.js: {error}. {fix}"
    version = output.strip()
    numbers = _version_numbers(version)
    if numbers is None:
        return f"Node.js: unrecognized version {version!r}. {fix}"
    if numbers < _NODE_MINIMUM:
        return f"Node.js: {version} is too old. {fix}"
    return f"Node.js: {version}"


def _ffmpeg_status() -> list[str]:
    lines = []
    fix = "Install an FFmpeg build with ffprobe, libx264 and AAC (Homebrew: brew install ffmpeg)."
    for program in ("ffmpeg", "ffprobe"):
        output, error = _command(program, "-version")
        if error:
            lines.append(f"{program}: {error}. {fix}")
            continue
        version = output.splitlines()
        lines.append(version[0] if version else f"{program}: version output is empty")
        if program == "ffmpeg":
            encoders, error = _command("ffmpeg", "-hide_banner", "-encoders")
            if error:
                lines.append(f"FFmpeg encoders: {error}. {fix}")
                continue
            available = set(re.findall(r"^\s*[AVS][A-Z.]{5}\s+(\S+)", encoders, re.MULTILINE))
            missing = [name for name in ("libx264", "aac") if name not in available]
            if missing:
                lines.append(f"FFmpeg encoders missing: {', '.join(missing)}. {fix}")
            else:
                lines.append("FFmpeg encoders: libx264 and AAC available")
    return lines


def _tk_status() -> str:
    try:
        import tkinter
    except (ImportError, OSError):
        return "Tk: unavailable. On macOS install python-tk@3.12 and use Python 3.12 as described in README.md."
    return f"Tk: {tkinter.TkVersion} (Python bindings available)"


def diagnostics() -> str:
    """Return local dependency versions and repair suggestions."""
    pins = _pins()
    return "\n".join([
        f"Python: {sys.version.split()[0]}",
        _tk_status(),
        _package_status("yt-dlp", pins.get("yt-dlp")),
        _package_status("yt-dlp-ejs", pins.get("yt-dlp-ejs")),
        _node_status(),
        *_ffmpeg_status(),
    ])


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_latest() -> str:
    """Check PyPI for the latest yt-dlp release on explicit user request."""
    installed = _installed("yt-dlp")
    try:
        opener = build_opener(_NoRedirects())
        with opener.open(_PYPI_PROJECT, timeout=5) as response:
            contents = response.read(_PYPI_RESPONSE_LIMIT + 1)
        if len(contents) > _PYPI_RESPONSE_LIMIT:
            raise ValueError("response exceeds size limit")
        latest = json.loads(contents)["info"]["version"]
        if not isinstance(latest, str) or _version_numbers(latest) is None:
            raise ValueError("unrecognized release version")
    except (URLError, OSError, ValueError, KeyError, TypeError):
        return "Could not check the latest yt-dlp release on PyPI. Try again later."

    if installed is None:
        return f"PyPI has yt-dlp {latest}. yt-dlp is missing locally. See README.md to set up Framecut."
    if installed == latest:
        return f"yt-dlp {installed} matches the latest release listed on PyPI."
    installed_numbers = _version_numbers(installed)
    if installed_numbers and installed_numbers < _version_numbers(latest):
        return f"PyPI has a newer yt-dlp release ({latest}). Installed: {installed}. See README.md for upgrade instructions."
    return f"PyPI lists yt-dlp {latest}. Installed: {installed}."



if __name__ == "__main__":
    print(diagnostics())
