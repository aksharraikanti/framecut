from dataclasses import dataclass
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .clipping import clip_range
from .export import export
from .formats import Format, select_formats
from .retrieval import extract, normalize_url, retrieve


@dataclass(frozen=True)
class Video:
    url: str
    title: str
    duration: float
    formats: list[Format]


def parse_time(raw):
    value = raw.strip()
    if not re.fullmatch(r"(?:[0-9]+:){0,2}[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("Enter seconds, MM:SS or HH:MM:SS with optional decimal seconds.")
    fields = list(map(float, value.split(":")))
    seconds = sum(n * 60 ** i for i, n in enumerate(reversed(fields)))
    if any(n >= 60 for n in fields[1:]) or not math.isfinite(seconds):
        raise ValueError("Use values below 60 after each colon.")
    return seconds


def inspect_video(url):
    url = normalize_url(url)
    info = extract(url)
    duration = float(info.get("duration") or 0)
    if info.get("is_live") or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Select a recorded video with a known duration.")
    return Video(url, info.get("title") or "Video", duration, select_formats(info))


def save_video(video, choice, folder, start, end, precise, progress):
    span = clip_range(start, end, video.duration)
    if choice not in video.formats or not folder.is_dir():
        raise ValueError("Refresh formats and choose an existing output folder.")
    title = re.sub(r"[^\w .-]", "_", video.title).strip(". ")[:45] or "Video"
    suffix = ".mp4" if precise and not span.whole else ".mkv"
    name = title if span.whole else f"{title} ({start:.3f}-{end:.3f})"
    target = folder / (name + suffix)
    i = 1
    while target.exists():
        target = folder / f"{name} ({i}){suffix}"
        i += 1
    with TemporaryDirectory(dir=folder, prefix=".framecut-") as temp:
        progress(0, "Refreshing stream links…")
        source = retrieve(normalize_url(video.url), choice.selector, Path(temp),
                          lambda f, msg: progress(.75 * f, msg))
        progress(.75, "Preparing export…")
        export(source, target, start, end, video.duration, precise,
               lambda f, msg: progress(.75 + .25 * f, msg))
    return target
